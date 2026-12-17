"""Deterministic GST checks: GSTIN checksum, state codes, tax-type and totals.

Kept separate from the AI extraction so the maths is exact and testable.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# GST state / UT codes (first two digits of a GSTIN).
STATE_CODES: dict[str, str] = {
    "01": "Jammu and Kashmir", "02": "Himachal Pradesh", "03": "Punjab", "04": "Chandigarh",
    "05": "Uttarakhand", "06": "Haryana", "07": "Delhi", "08": "Rajasthan", "09": "Uttar Pradesh",
    "10": "Bihar", "11": "Sikkim", "12": "Arunachal Pradesh", "13": "Nagaland", "14": "Manipur",
    "15": "Mizoram", "16": "Tripura", "17": "Meghalaya", "18": "Assam", "19": "West Bengal",
    "20": "Jharkhand", "21": "Odisha", "22": "Chhattisgarh", "23": "Madhya Pradesh", "24": "Gujarat",
    "25": "Daman and Diu", "26": "Dadra and Nagar Haveli and Daman and Diu", "27": "Maharashtra",
    "28": "Andhra Pradesh (old)", "29": "Karnataka", "30": "Goa", "31": "Lakshadweep", "32": "Kerala",
    "33": "Tamil Nadu", "34": "Puducherry", "35": "Andaman and Nicobar Islands", "36": "Telangana",
    "37": "Andhra Pradesh", "38": "Ladakh", "97": "Other Territory", "99": "Centre Jurisdiction",
}

_GSTIN_RE = re.compile(r"^[0-9]{2}[A-Z0-9]{10}[0-9A-Z]Z[0-9A-Z]$")
_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
_HSN_RE = re.compile(r"^\d{4}(\d{2}){0,2}$")


def gstin_checksum(first14: str) -> str:
    total = 0
    for i, ch in enumerate(first14):
        product = _CHARS.index(ch) * (1 if i % 2 == 0 else 2)
        total += product // 36 + product % 36
    return _CHARS[(36 - total % 36) % 36]


def check_gstin(value: str | None) -> tuple[str | None, str | None]:
    """Return (normalized GSTIN or None, problem or None)."""
    if not value:
        return None, None
    gstin = re.sub(r"[\s-]", "", value).upper()
    if not _GSTIN_RE.match(gstin):
        return gstin, "is not in GSTIN format (15 characters: state code + PAN + entity + Z + check digit)"
    if gstin[:2] not in STATE_CODES:
        return gstin, f"has an unknown state code '{gstin[:2]}'"
    if gstin_checksum(gstin[:14]) != gstin[14]:
        return gstin, "fails the GSTIN checksum (likely a typo or misread character)"
    return gstin, None


def state_code_for(place: str | None) -> str | None:
    """Map a place-of-supply text like '29-Karnataka' or 'Karnataka (29)' to a state code."""
    if not place:
        return None
    digits = re.search(r"\b(\d{2})\b", place)
    if digits and digits.group(1) in STATE_CODES:
        return digits.group(1)
    lowered = place.lower()
    for code, name in STATE_CODES.items():
        if name.lower() in lowered:
            return code
    return None


@dataclass
class Check:
    name: str
    ok: bool
    detail: str

    def as_dict(self) -> dict[str, object]:
        return {"check": self.name, "ok": self.ok, "detail": self.detail}


def _close(a: float, b: float, tolerance: float) -> bool:
    return abs(a - b) <= tolerance


def _money(x: float) -> str:
    return f"{x:,.2f}"


def validate_invoice(inv: dict) -> list[Check]:
    checks: list[Check] = []

    vendor_gstin, vendor_problem = check_gstin(inv.get("vendor_gstin"))
    buyer_gstin, buyer_problem = check_gstin(inv.get("buyer_gstin"))
    if vendor_gstin:
        checks.append(Check("Vendor GSTIN", vendor_problem is None,
                            f"{vendor_gstin} {vendor_problem}" if vendor_problem else f"{vendor_gstin} is valid ({STATE_CODES[vendor_gstin[:2]]})"))
    else:
        checks.append(Check("Vendor GSTIN", False, "No vendor GSTIN found on the invoice."))
    if buyer_gstin:
        checks.append(Check("Buyer GSTIN", buyer_problem is None,
                            f"{buyer_gstin} {buyer_problem}" if buyer_problem else f"{buyer_gstin} is valid ({STATE_CODES[buyer_gstin[:2]]})"))

    cgst = float(inv.get("cgst_amount") or 0)
    sgst = float(inv.get("sgst_amount") or 0)
    igst = float(inv.get("igst_amount") or 0)
    cess = float(inv.get("cess_amount") or 0)
    taxable = float(inv.get("taxable_value") or 0)
    total = float(inv.get("total_amount") or 0)
    round_off = float(inv.get("round_off") or 0)

    # Intra-state (CGST+SGST) vs inter-state (IGST).
    supplier_state = vendor_gstin[:2] if vendor_gstin and not vendor_problem else None
    supply_state = state_code_for(inv.get("place_of_supply")) or (buyer_gstin[:2] if buyer_gstin and not buyer_problem else None)
    if supplier_state and supply_state:
        intra = supplier_state == supply_state
        where = f"{STATE_CODES[supplier_state]} → {STATE_CODES[supply_state]}"
        if intra:
            ok = igst == 0 and (cgst > 0 or sgst > 0 or taxable == 0)
            checks.append(Check("Tax type", ok, f"Intra-state ({where}): expects CGST + SGST, no IGST." + ("" if ok else f" Found IGST {_money(igst)}.")))
            if cgst or sgst:
                checks.append(Check("CGST = SGST", _close(cgst, sgst, 0.5), f"CGST {_money(cgst)} vs SGST {_money(sgst)}."))
        else:
            ok = cgst == 0 and sgst == 0 and (igst > 0 or taxable == 0)
            checks.append(Check("Tax type", ok, f"Inter-state ({where}): expects IGST only." + ("" if ok else f" Found CGST {_money(cgst)} / SGST {_money(sgst)}.")))

    # Total = taxable + taxes + cess + round-off.
    if total:
        expected = taxable + cgst + sgst + igst + cess + round_off
        checks.append(Check(
            "Invoice total", _close(expected, total, 1.0),
            f"Taxable {_money(taxable)} + tax {_money(cgst + sgst + igst + cess)}"
            + (f" + round-off {_money(round_off)}" if round_off else "")
            + f" = {_money(expected)}; invoice says {_money(total)}.",
        ))

    lines = inv.get("line_items") or []
    line_values = [float(li.get("taxable_value")) for li in lines if li.get("taxable_value") is not None]
    if line_values and taxable:
        line_sum = sum(line_values)
        tol = max(1.0, taxable * 0.005)
        checks.append(Check("Line items sum", _close(line_sum, taxable, tol),
                            f"Line items add up to {_money(line_sum)}; taxable value is {_money(taxable)}."))

    # Tax implied by per-line GST rates.
    rated = [li for li in lines if li.get("taxable_value") is not None and li.get("gst_rate_percent") is not None]
    if rated and len(rated) == len(lines):
        expected_tax = sum(float(li["taxable_value"]) * float(li["gst_rate_percent"]) / 100 for li in rated)
        actual_tax = cgst + sgst + igst
        tol = max(1.0, expected_tax * 0.01)
        checks.append(Check("Tax vs GST rates", _close(expected_tax, actual_tax, tol),
                            f"Line rates imply tax of {_money(expected_tax)}; invoice charges {_money(actual_tax)}."))

    for li in lines:
        q, r, v = li.get("quantity"), li.get("rate"), li.get("taxable_value")
        if q is not None and r is not None and v is not None and not _close(float(q) * float(r), float(v), max(1.0, float(v) * 0.01)):
            checks.append(Check("Line maths", False, f"'{li.get('description', '')[:40]}': {q} × {_money(float(r))} ≠ {_money(float(v))} (a discount may explain this)."))

    bad_codes = [li.get("hsn_sac") for li in lines if li.get("hsn_sac") and not _HSN_RE.match(re.sub(r"\s", "", str(li["hsn_sac"])))]
    if bad_codes:
        checks.append(Check("HSN/SAC codes", False, f"Unusual codes (expected 4, 6 or 8 digits): {', '.join(map(str, bad_codes[:5]))}."))

    return checks
