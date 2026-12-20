# Organiser skills: ERPNext and Odoo

Two skills let an AI agent run a whole organisation (hospital, school, office,
shop, projects) through the ERP the organisation already uses. openGate does
not host the ERP: each user connects **their own** ERPNext or Odoo server on
the dashboard's Connections page, and every call runs with that user's own
permissions in the ERP.

| | ERPNext Organiser (`erpnext`) | Odoo Organiser (`odoo`) |
|---|---|---|
| Works with | ERPNext / Frappe v14+ (self-hosted, Frappe Cloud) | Odoo 14-19, Community or Enterprise (self-hosted, odoo.sh; odoo.com needs a Custom plan for the external API) |
| Connect with | site address + API Key + API Secret | address + database + login + API key |
| Hospital | Healthcare app (Marley Health): Patient, Patient Appointment, Patient Encounter, Lab Test, Inpatient Record | community/OCA hospital modules, or Contacts + Calendar + Project |
| School | Education app: Student, Program Enrollment, Course Schedule, Student Attendance, Fees, Assessment Result | OCA/third-party school modules, or Contacts + Events + Invoicing |
| Office / HR | Employee, Attendance, Leave Application, Expense Claim, Salary Slip | hr.employee, hr.attendance, hr.leave, hr.expense |
| Projects / work | Project, Task, Timesheet, Issue, ToDo | project.project, project.task, account.analytic.line, helpdesk.ticket |
| Sales, buying, stock, accounts | Customer, Quotation, Sales Order, Sales Invoice, Purchase Order, Item, Stock Entry, Payment Entry | res.partner, crm.lead, sale.order, account.move, purchase.order, product.product, stock.quant |
| Price | 1 credit per successful call | 1 credit per successful call |

## Tools

**ERPNext:** `erpnext_list_doctypes`, `erpnext_describe_doctype`,
`erpnext_list_documents`, `erpnext_get_document`, `erpnext_count_documents`,
`erpnext_create_document`, `erpnext_update_document`,
`erpnext_submit_document`, `erpnext_cancel_document`,
`erpnext_delete_document`, `erpnext_run_report`.

**Odoo:** `odoo_list_models`, `odoo_describe_model`, `odoo_search_records`,
`odoo_get_record`, `odoo_count_records`, `odoo_group_totals`,
`odoo_create_record`, `odoo_update_record`, `odoo_delete_record`,
`odoo_run_action`, `odoo_post_message`.

Both ERPs are generic (every record type is a DocType or model), so the agent
first discovers the type and its fields, then reads or writes. Example asks:

- "How many patients have appointments tomorrow? List them with their doctor."
- "Mark Class 8B's attendance for today: everyone present except Riya and Aman."
- "Create a task 'Renew fire licence' in the Admin project, due 31 Jan, for Meena."
- "Total this month's invoices by customer and show who still owes money."
- "Confirm quotation S00042" (Odoo `action_confirm`, asks for confirmation first).

## Safety

- Credentials are checked by signing in once, then stored Fernet-encrypted in
  `oauth_connections` (`core/credentials.py`); the dashboard only ever sees the
  site address and a key hint.
- The server address must resolve to a **public** IP: localhost, private
  networks and cloud metadata are refused before every request, redirects are
  not followed, and responses are capped at 8 MB (`core/instance.py`). An ERP
  that only runs on a laptop or office LAN needs a public address (or a tunnel
  such as Cloudflare Tunnel) to be reachable from the hosted gateway.
- Irreversible steps need `confirm=true`: ERPNext submit/cancel/delete, Odoo
  delete and workflow actions. Odoo actions are limited to `action_*` and
  `button_*` methods; no arbitrary method calls. Odoo chatter posts are
  internal notes unless the agent asks to message followers.
- Recommend that organisations create a dedicated ERP user with only the roles
  the agent needs, and generate the API key for that user.

## Code

- `core/instance.py`: URL cleaning, SSRF-safe request helper, Markdown output helpers.
- `core/erpnext.py`, `core/odoo.py`: small API clients (Frappe REST; Odoo JSON-RPC `common.authenticate` + `object.execute_kw`, uid cached 10 minutes).
- `skills/erpnext/`, `skills/odoo/`: the tools.
- `dashboard/src/app/dashboard/connections/business-app-card.tsx`: the two Connections cards.

Tool design follows four MIT-licensed projects, credited in
[third-party-skills.md](third-party-skills.md). The code was rewritten to
openGate's skill pattern; no upstream files are included.

## Not yet

- Odoo 19 External JSON-2 API (JSON-RPC still works in 19; Odoo plans to
  remove it in Odoo 22).
- Attachments / file upload, and a curated "outcome" layer per vertical (e.g.
  ready-made hospital or school workflows) on top of these generic tools.
