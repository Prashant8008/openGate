"""gst_invoice_processor: read a PDF/image invoice and return checked GST data.

1. Download the file with ``core.http.safe_fetch`` (public URLs only, 15 MB cap).
2. Gemini reads it and fills a strict Pydantic schema (no free-form JSON).
3. ``gst.py`` checks the result in plain Python: GSTIN checksums, state codes,
   CGST/SGST vs IGST, totals, line sums and HSN/SAC formats.
4. Credits are charged only after all of that succeeded.

Nothing is written to disk; the file is sent to the model in memory.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any, Literal

from mcp.server.mcpserver.exceptions import ToolError
from pydantic import BaseModel, Field

from core.http import normalize_url, safe_fetch
from core.llm import file_part, generate_structured
from core.skillkit import SkillInfo

SKILL = SkillInfo.from_handler(__file__)
MAX_DOWNLOAD_BYTES = 15 * 1024 * 1024


def _load_gst_module() -> Any:
    # Skills are imported by file path, so load the sibling module the same way.
    name = "opengate_skills.gst_invoice_processor.gst"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name("gst.py"))
    module = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    sys.modules[name] = module
    spec.loader.exec_module(module)  # type: ignore[union-attr]
    return module


gst = _load_gst_module()


# --------------------------------------------------------------------------- extraction schema
class LineItem(BaseModel):
    description: str
    hsn_sac: str | None = Field(None, description="HSN (goods) or SAC (services) code, digits only")
    quantity: float | None = None
    unit: str | None = None
    rate: float | None = Field(None, description="Price per unit before tax")
    taxable_value: float | None = Field(None, description="Line amount before GST")
    gst_rate_percent: float | None = Field(None, description="Total GST rate for the line, e.g. 18")


class InvoiceExtraction(BaseModel):
    is_invoice: bool = Field(description="False if the document is not an invoice, bill or credit/debit note")
    document_type: Literal["tax_invoice", "bill_of_supply", "credit_note", "debit_note", "proforma", "receipt", "other"]
    vendor_name: str | None = None
    vendor_gstin: str | None = None
    vendor_address: str | None = None
    buyer_name: str | None = None
    buyer_gstin: str | None = None
    place_of_supply: str | None = Field(None, description="As printed, e.g. '29-Karnataka'")
    invoice_number: str | None = None
    invoice_date: str | None = Field(None, description="YYYY-MM-DD")
    due_date: str | None = Field(None, description="YYYY-MM-DD")
    currency: str = Field("INR", description="ISO code, e.g. INR, USD")
    reverse_charge: bool | None = None
    irn: str | None = Field(None, description="e-invoice IRN if printed")
    line_items: list[LineItem] = Field(default_factory=list)
    taxable_value: float | None = Field(None, description="Total before tax")
    cgst_amount: float | None = None
    sgst_amount: float | None = Field(None, description="SGST or UTGST")
    igst_amount: float | None = None
    cess_amount: float | None = None
    round_off: float | None = Field(None, description="Signed round-off amount")
    total_amount: float | None = Field(None, description="Grand total payable")


PROMPT = """You are an expert Indian GST and B2B accounts assistant.
Read the attached invoice and fill the schema exactly as printed on the document.
Rules:
- Copy GSTINs, invoice numbers and HSN/SAC codes character by character; never guess. Use null if absent or unreadable.
- Amounts are plain numbers without currency symbols or thousands separators.
- Dates as YYYY-MM-DD.
- taxable_value is the total before tax; total_amount is the final payable amount.
- If CGST/SGST/IGST are only given as rates, compute the amounts from the taxable value.
- Set is_invoice=false if this is not an invoice, bill, receipt or credit/debit note.
Do not do any validation yourself; just extract."""


def _detect_mime(body: bytes, content_type: str) -> str:
    head = body[:16]
    if head.lstrip().startswith(b"%PDF"):
        return "application/pdf"
    if head.startswith(b"\x89PNG"):
        return "image/png"
    if head.startswith(b"\xff\xd8"):
        return "image/jpeg"
    if head[:4] == b"RIFF" and body[8:12] == b"WEBP":
        return "image/webp"
    if content_type in ("image/heic", "image/heif"):
        return content_type
    raise ToolError("That URL did not return a PDF or an image (PNG, JPEG, WEBP, HEIC).")


def _summary(inv: dict, checks: list) -> str:
    def money(x: Any) -> str:
        return "—" if x is None else f"{float(x):,.2f}"

    cur = inv.get("currency") or "INR"
    failed = [c for c in checks if not c.ok]
    status = "✅ All checks passed" if not failed else f"⚠️ {len(failed)} check(s) need attention"
    lines = [
        f"# Invoice {inv.get('invoice_number') or '(no number)'}",
        f"**{inv.get('vendor_name') or 'Unknown vendor'}** → {inv.get('buyer_name') or 'unknown buyer'}, "
        f"dated {inv.get('invoice_date') or 'unknown'}",
        f"Taxable {cur} {money(inv.get('taxable_value'))} · CGST {money(inv.get('cgst_amount'))} · "
        f"SGST {money(inv.get('sgst_amount'))} · IGST {money(inv.get('igst_amount'))} · "
        f"**Total {cur} {money(inv.get('total_amount'))}**",
        "",
        f"## Checks: {status}",
    ]
    lines += [f"- {'✅' if c.ok else '⚠️'} **{c.name}**: {c.detail}" for c in checks]
    return "\n".join(lines)


def register_tools(
    mcp: Any,
    get_current_user: Callable[[], Any],
    deduct_credits: Callable[[str, int, str], Awaitable[int]],
) -> None:
    @mcp.tool(
        name="process_gst_invoice",
        description=(
            "Extract structured GST data from a PDF or image invoice at a public URL: vendor/buyer, GSTINs, "
            "invoice number and date, HSN/SAC line items, CGST/SGST/IGST, totals. Then validate GSTIN checksums, "
            "intra- vs inter-state tax type and that the maths adds up. Returns a summary plus JSON "
            f"ready for Tally, Zoho or Google Sheets. {SKILL.cost_text}"
        ),
    )
    async def process_gst_invoice(file_url: str) -> str:
        user = SKILL.require_user(get_current_user)

        result = await safe_fetch(
            normalize_url(file_url),
            max_bytes=MAX_DOWNLOAD_BYTES,
            accept="application/pdf,image/*;q=0.9,*/*;q=0.5",
        )
        mime = _detect_mime(result.body, result.content_type)

        extraction = await generate_structured(InvoiceExtraction, [file_part(result.body, mime), PROMPT])
        if not extraction.is_invoice:
            raise ToolError("This document doesn't look like an invoice, bill or credit/debit note.")

        invoice = extraction.model_dump(exclude={"is_invoice"})
        for key in ("vendor_gstin", "buyer_gstin"):
            normalized, _ = gst.check_gstin(invoice.get(key))
            invoice[key] = normalized
        checks = gst.validate_invoice(invoice)
        tax_math_valid = all(c.ok for c in checks if c.name not in ("Vendor GSTIN", "Buyer GSTIN", "HSN/SAC codes"))

        payload = {
            "invoice": invoice,
            "validation": {
                "tax_math_valid": tax_math_valid,
                "all_checks_passed": all(c.ok for c in checks),
                "checks": [c.as_dict() for c in checks],
            },
            "source_url": result.url,
        }
        footer = await SKILL.charge(deduct_credits, user)
        return f"{_summary(invoice, checks)}\n\n```json\n{json.dumps(payload, ensure_ascii=False, indent=2)}\n```{footer}"
