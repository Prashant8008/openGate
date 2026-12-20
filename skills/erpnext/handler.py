"""erpnext: run an organisation from the user's own ERPNext / Frappe site.

ERPNext is generic: every record type is a DocType (Patient, Student, Employee,
Project, Task, Customer, Sales Invoice, Item, ...), so a small set of generic
tools covers hospitals, schools, offices and projects. The agent discovers
DocTypes and their fields first, then reads and writes documents.

Credentials come from the Connections page (``core.credentials``, provider
``erpnext``). Everything runs with the user's own ERPNext permissions.
Destructive steps (delete, cancel) need ``confirm=true``; submit too, because a
submitted document can't be edited any more.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from mcp.server.mcpserver.exceptions import ToolError

from core.credentials import user_credentials
from core.erpnext import ERPNextClient, check_doctype, check_name
from core.instance import clip, json_block, markdown_table, site_label
from core.skillkit import SkillInfo

SKILL = SkillInfo.from_handler(__file__)

FILTERS_HELP = (
    "filters is a list like [[\"status\",\"=\",\"Open\"],[\"posting_date\",\">=\",\"2026-12-01\"]] "
    "or a dict like {\"customer\": \"ACME\"}; operators: = != > < >= <= like 'not like' in 'not in' between 'is' (set / not set)."
)
_DEFAULT_FIELDS = ["name", "modified"]


def _client(user: Any) -> ERPNextClient:
    creds = user_credentials(user, "erpnext")
    return ERPNextClient(creds["url"], creds["api_key"], creds["api_secret"])


def _check_filters(filters: Any) -> Any:
    if filters in (None, "", [], {}):
        return None
    if not isinstance(filters, (list, dict)):
        raise ToolError(FILTERS_HELP)
    return filters


def _check_fields(fields: list[str] | None) -> list[str]:
    if not fields:
        return list(_DEFAULT_FIELDS)
    if len(fields) > 40:
        raise ToolError("Ask for at most 40 fields.")
    clean = []
    for f in fields:
        f = str(f).strip()
        if not f or len(f) > 140 or any(c in f for c in ";\n"):
            raise ToolError(f"'{f}' is not a valid field name.")
        clean.append(f)
    return clean


_READ_ONLY = {"doctype", "docstatus", "owner", "creation", "modified", "modified_by"}


def _check_data(data: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise ToolError("data must be an object of field values, e.g. {\"customer_name\": \"ACME\"}.")
    clean = {k: v for k, v in data.items() if k not in _READ_ONLY}
    if not clean:
        raise ToolError("Give the fields to set in data. Use the submit/cancel tools to change docstatus.")
    return clean


def _short_doc(doc: dict[str, Any]) -> dict[str, Any]:
    """Drop bookkeeping noise but keep child tables."""
    noise = {"owner", "creation", "modified_by", "idx", "doctype", "parent", "parentfield", "parenttype", "_user_tags", "_comments", "_assign", "_liked_by"}
    out: dict[str, Any] = {}
    for key, value in doc.items():
        if key in noise or value in (None, "", []):
            continue
        if isinstance(value, list):
            value = [_short_doc(row) if isinstance(row, dict) else row for row in value]
        out[key] = value
    return out


def register_tools(
    mcp: Any,
    get_current_user: Callable[[], Any],
    deduct_credits: Callable[[str, int, str], Awaitable[int]],
) -> None:
    cost = SKILL.cost_text

    @mcp.tool(
        name="erpnext_list_doctypes",
        description=(
            "List the record types (DocTypes) on the user's ERPNext site, optionally filtered by a word "
            "(e.g. 'patient', 'student', 'leave', 'task') or by module (e.g. Healthcare, Education, HR, Projects, Selling). "
            f"Use this first to find the right DocType name. {cost}"
        ),
    )
    async def erpnext_list_doctypes(search: str = "", module: str = "", limit: int = 60) -> str:
        user = SKILL.require_user(get_current_user)
        client = _client(user)
        rows = await client.list_doctypes(search.strip()[:60], module.strip()[:60], max(1, min(limit, 200)))
        if not rows:
            raise ToolError("No DocTypes matched. Try a shorter word, or leave search empty.")
        for r in rows:
            r["submittable"] = "yes" if r.get("is_submittable") else ""
            r["single"] = "yes" if r.get("issingle") else ""
        text = f"# DocTypes on {site_label(client.url)} ({len(rows)})\n\n" + markdown_table(rows, ["name", "module", "submittable", "single"])
        return clip(text) + await SKILL.charge(deduct_credits, user)

    @mcp.tool(
        name="erpnext_describe_doctype",
        description=(
            "Show the fields of one DocType (field name, label, type, required, linked DocType, options) so you can "
            f"build filters or create records correctly. {cost}"
        ),
    )
    async def erpnext_describe_doctype(doctype: str) -> str:
        user = SKILL.require_user(get_current_user)
        doctype = check_doctype(doctype)
        meta = await _client(user).doctype_meta(doctype)
        skip = {"Section Break", "Column Break", "Tab Break", "HTML", "Fold", "Heading", "Button"}
        rows = []
        for f in meta.get("fields") or []:
            if f.get("fieldtype") in skip:
                continue
            options = str(f.get("options") or "").replace("\n", " / ")
            rows.append(
                {
                    "field": f.get("fieldname"),
                    "label": f.get("label"),
                    "type": f.get("fieldtype"),
                    "required": "yes" if f.get("reqd") else "",
                    "options / link": options[:80],
                }
            )
        flags = []
        if meta.get("is_submittable"):
            flags.append("submittable (draft -> submit -> cancel)")
        if meta.get("istable"):
            flags.append("child table (edit it through its parent)")
        if meta.get("autoname"):
            flags.append(f"naming: {meta['autoname']}")
        head = f"# {doctype}\nModule: {meta.get('module', '-')}" + (f"\n{'; '.join(flags)}" if flags else "")
        text = head + "\n\n" + markdown_table(rows, ["field", "label", "type", "required", "options / link"])
        return clip(text) + await SKILL.charge(deduct_credits, user)

    @mcp.tool(
        name="erpnext_list_documents",
        description=(
            "List documents of a DocType with optional filters, fields, sort and paging. "
            f"{FILTERS_HELP} order_by like 'modified desc'. limit up to 100; use start to page. {cost}"
        ),
    )
    async def erpnext_list_documents(
        doctype: str,
        filters: list[Any] | dict[str, Any] | None = None,
        fields: list[str] | None = None,
        order_by: str = "modified desc",
        limit: int = 20,
        start: int = 0,
    ) -> str:
        user = SKILL.require_user(get_current_user)
        doctype = check_doctype(doctype)
        cols = _check_fields(fields)
        order_by = order_by.strip()[:100]
        if any(c in order_by for c in ";()"):
            raise ToolError("order_by should look like 'modified desc' or 'posting_date asc'.")
        limit = max(1, min(limit, 100))
        rows = await _client(user).list_docs(
            doctype, fields=cols, filters=_check_filters(filters), order_by=order_by, limit=limit, start=max(0, start)
        )
        if not rows:
            text = f"No {doctype} documents matched."
        else:
            columns = cols if "*" not in cols else list(rows[0].keys())[:12]
            text = f"# {doctype}: {len(rows)} shown (from #{start + 1})\n\n" + markdown_table(rows, columns)
            if len(rows) == limit:
                text += f"\n\n_More may exist: call again with start={start + limit}._"
        return clip(text) + await SKILL.charge(deduct_credits, user)

    @mcp.tool(
        name="erpnext_get_document",
        description=f"Get one document with all its fields and child tables (items, taxes, ...). {cost}",
    )
    async def erpnext_get_document(doctype: str, name: str) -> str:
        user = SKILL.require_user(get_current_user)
        doc = await _client(user).get_doc(check_doctype(doctype), check_name(name))
        status = {0: "Draft", 1: "Submitted", 2: "Cancelled"}.get(doc.get("docstatus"), "")
        text = f"# {doctype} {doc.get('name', name)}" + (f" ({status})" if status else "") + "\n\n" + json_block(_short_doc(doc))
        return clip(text) + await SKILL.charge(deduct_credits, user)

    @mcp.tool(
        name="erpnext_count_documents",
        description=f"Count documents of a DocType, optionally with filters. {FILTERS_HELP} {cost}",
    )
    async def erpnext_count_documents(doctype: str, filters: list[Any] | dict[str, Any] | None = None) -> str:
        user = SKILL.require_user(get_current_user)
        doctype = check_doctype(doctype)
        n = await _client(user).count(doctype, _check_filters(filters))
        return f"{n:,} {doctype} document(s) match." + await SKILL.charge(deduct_credits, user)

    @mcp.tool(
        name="erpnext_create_document",
        description=(
            "Create a document, e.g. a Patient Appointment, Student, Employee leave application, Task, Customer or "
            "Sales Invoice. data holds field values; child tables are lists of objects (e.g. items). "
            "Submittable documents are created as Draft. Check required fields with erpnext_describe_doctype first, "
            f"and confirm the details with the user before creating. {cost}"
        ),
    )
    async def erpnext_create_document(doctype: str, data: dict[str, Any]) -> str:
        user = SKILL.require_user(get_current_user)
        doctype = check_doctype(doctype)
        doc = await _client(user).create(doctype, _check_data(data))
        text = f"Created {doctype} **{doc.get('name', '?')}**" + (" as Draft." if doc.get("docstatus") == 0 else ".")
        return text + "\n\n" + clip(json_block(_short_doc(doc))) + await SKILL.charge(deduct_credits, user)

    @mcp.tool(
        name="erpnext_update_document",
        description=(
            "Change fields on an existing document (only the fields given in data change). Submitted documents "
            f"can only change fields marked 'allow on submit'. {cost}"
        ),
    )
    async def erpnext_update_document(doctype: str, name: str, data: dict[str, Any]) -> str:
        user = SKILL.require_user(get_current_user)
        doctype, name = check_doctype(doctype), check_name(name)
        doc = await _client(user).update(doctype, name, _check_data(data))
        changed = {k: doc.get(k) for k in data if k in doc}
        return f"Updated {doctype} **{name}**.\n\n" + clip(json_block(changed)) + await SKILL.charge(deduct_credits, user)

    @mcp.tool(
        name="erpnext_submit_document",
        description=(
            "Submit a Draft document (invoice, order, stock entry, leave application, ...), which posts it and locks it. "
            f"Ask the user first and pass confirm=true. {cost}"
        ),
    )
    async def erpnext_submit_document(doctype: str, name: str, confirm: bool = False) -> str:
        user = SKILL.require_user(get_current_user)
        doctype, name = check_doctype(doctype), check_name(name)
        if not confirm:
            raise ToolError(f"Submitting locks {doctype} {name}. Ask the user, then call again with confirm=true.")
        doc = await _client(user).submit(doctype, name)
        return f"Submitted {doctype} **{doc.get('name', name)}**." + await SKILL.charge(deduct_credits, user)

    @mcp.tool(
        name="erpnext_cancel_document",
        description=f"Cancel a Submitted document (reverses its postings). Ask the user first and pass confirm=true. {cost}",
    )
    async def erpnext_cancel_document(doctype: str, name: str, confirm: bool = False) -> str:
        user = SKILL.require_user(get_current_user)
        doctype, name = check_doctype(doctype), check_name(name)
        if not confirm:
            raise ToolError(f"Cancelling reverses {doctype} {name}. Ask the user, then call again with confirm=true.")
        await _client(user).cancel(doctype, name)
        return f"Cancelled {doctype} **{name}**." + await SKILL.charge(deduct_credits, user)

    @mcp.tool(
        name="erpnext_delete_document",
        description=f"Permanently delete a Draft or Cancelled document. Ask the user first and pass confirm=true. {cost}",
    )
    async def erpnext_delete_document(doctype: str, name: str, confirm: bool = False) -> str:
        user = SKILL.require_user(get_current_user)
        doctype, name = check_doctype(doctype), check_name(name)
        if not confirm:
            raise ToolError(f"Deleting {doctype} {name} can't be undone. Ask the user, then call again with confirm=true.")
        await _client(user).delete(doctype, name)
        return f"Deleted {doctype} **{name}**." + await SKILL.charge(deduct_credits, user)

    @mcp.tool(
        name="erpnext_run_report",
        description=(
            "Run a script or query report by its name, e.g. 'General Ledger', 'Accounts Receivable', 'Stock Balance', "
            "'Employee Leave Balance', 'Project Summary'. filters is an object of the report's filters "
            f"(most need company, and from_date / to_date as YYYY-MM-DD). Returns up to 100 rows. {cost}"
        ),
    )
    async def erpnext_run_report(report_name: str, filters: dict[str, Any] | None = None) -> str:
        user = SKILL.require_user(get_current_user)
        report_name = " ".join(report_name.split())
        if not report_name or len(report_name) > 140:
            raise ToolError("Give the report's name as shown in ERPNext.")
        result = await _client(user).run_report(report_name, filters or {})
        columns_meta = result.get("columns") or []
        rows = result.get("result") or []
        cols: list[str] = []
        labels: dict[str, str] = {}
        for c in columns_meta:
            if isinstance(c, dict):
                key = c.get("fieldname") or c.get("label")
                labels[str(key)] = str(c.get("label") or key)
            else:  # "Label:Type/Options:Width"
                key = str(c).split(":", 1)[0]
                labels[key] = key
            cols.append(str(key))
        table_rows = []
        for r in rows[:100]:
            if isinstance(r, dict):
                table_rows.append(r)
            elif isinstance(r, list):
                table_rows.append(dict(zip(cols, r)))
        if not table_rows:
            text = f"'{report_name}' returned no rows for these filters."
        else:
            cols = cols[:12]
            renamed = [{labels.get(c, c): row.get(c) for c in cols} for row in table_rows]
            text = f"# {report_name}: {len(rows)} row(s)" + (" (first 100 shown)" if len(rows) > 100 else "")
            text += "\n\n" + markdown_table(renamed, [labels.get(c, c) for c in cols])
        return clip(text) + await SKILL.charge(deduct_credits, user)
