# Café Quality Control (`cafe_qc`)

Centralized Quality Control MVP for **Odoo 20 Community** — configurable tests,
specifications, sampling plans and control points; automatic inspections from
purchase receipts, manufacturing output and delivery staging; two‑level
automatic evaluation; and QC‑controlled stock release built entirely on Odoo's
own stock engine.

> Standards in the demo data are **illustrative business examples**, not
> food‑safety norms. The QC Manager defines the real criteria.

## Requirements

- Odoo 20.0 Community
- Python 3.12+
- Core dependencies only: `stock`, `purchase_stock`, `mrp`, `sale_stock`, `mail`
- No Enterprise modules and no Enterprise `quality` / `quality_control` models.

## Installation

1. Copy `cafe_qc` into your addons path (e.g. `custom_addons/`).
2. Install the module:

   ```bash
   odoo-bin -d mydb -i cafe_qc --stop-after-init \
     --addons-path=/path/to/addons,/path/to/custom_addons
   ```

3. (Optional) load the demonstration environment:

   ```bash
   odoo-bin --addons-path=/path/to/addons,/path/to/custom_addons \
     module force-demo -d mydb
   ```

   In Odoo 20 demo data is not loaded by a plain install; `module force-demo`
   loads the demo datasets of the installed modules. `cafe_qc`'s own dataset
   loads first, so the QC records are available even if a later core dataset
   complains.

## One‑click warehouse setup

Open **Inventory ▸ Configuration ▸ Warehouses ▸ (your warehouse)** and click
**Configure QC Routes & Locations**. This:

- reuses Odoo's native **Quality Control** location (`wh_qc_stock_loc_id`),
- creates a **Quarantine** location as a *sibling of Stock* under the warehouse
  view (outside the Stock reservation subtree),
- sets the incoming route to **Receive, Quality Control, then Store (3 steps)**
  and the outgoing route to **Pick then Deliver (2 steps)**.

For multiple warehouses, each warehouse gets its own QC and quarantine
locations when created.

## Configuration flow (QC Manager)

`Quality Control ▸ Configuration`

1. **Quality Tests** — what is measured and how (`Measurement`, `Pass / Fail`,
   `Selection`; optional laboratory flag and unit).
2. **Specifications** (`qc.spec`) — product, version, acceptable criteria
   (`min`/`max` for measurements, option mapping for selections, failure
   severity, lab‑required). Approve freezes the version; use **New Version** to
   change criteria. Historical inspections keep their original spec.
3. **Sampling Plans** — fixed / percentage / complete‑batch sample size,
   random or manual selection, and acceptance rules
   (max failed *sample units* per severity).
4. **QC Teams** — members and a manager (used for assignment).
5. **Quality Control Points** — link product(s)/category + operation
   (purchase / manufacturing / delivery) + frequency + specification + sampling
   plan + team. Matching precedence: exact product → product category → global;
   equally specific conflicts raise a clear configuration error.

## Operational workflow

```
PURCHASE    Supplier → WH/Input → WH/Quality Control   [inspection created]
            approve  → WH/Stock        reject → WH/Quarantine

MRP         MO finish → WH/Quality Control             [inspection created]
            approve  → WH/Stock        reject → WH/Quarantine

DELIVERY    WH/Stock → WH/Output                       [inspection created]
            approve  → Output → Customer
```

Inspection states: `Draft → Sampling → Testing → Submitted → Approved
/ On Hold / Rejected / Cancelled`.
Evaluation results: `Pass / Fail / Inconclusive`.

**Generate Samples** creates the planned number of physical samples and one
frozen test entry per required specification line (once only). Entering results
is automatic: numeric values are compared with the frozen inclusive limits and
selection options map to accept/fail + severity. The batch result counts
**defective sample units per severity** and compares them with the sampling
plan's acceptance rules. Approval is blocked server‑side whenever criteria
fail, and only members of **QC Manager** may approve.

## Stock protection

- **No quant is ever written directly.** Every release/quarantine is a real
  `stock.move` created by `qc.disposition` and validated through Odoo.
- A `stock.move` may only leave `WH/Quality Control` or `WH/Quarantine` if it
  carries a persisted `qc_disposition_id` whose inspection is in the correct
  state — no context flag or UI trick can bypass it.
- Outgoing delivery validation (`stock.picking.button_validate`) is blocked for
  QC‑controlled products until an approved outgoing inspection exists.
- Odoo's native QC→Stock push rule is suppressed for controlled goods so
  manufacturing/receipt output cannot silently land in Stock.

## Menus

```
Quality Control
├── Dashboard                (grouped approval queue)
├── Inspections
├── Samples
├── Laboratory Results
├── Quality Alerts
└── Configuration
    ├── Quality Tests
    ├── Specifications
    ├── Sampling Plans
    ├── Quality Control Points
    └── QC Teams
```

The **Product** form gains a **Quality** tab (control points, approved
specification, inspection history, laboratory results, samples, alerts) and
smart buttons for Inspections / Lab Results / Quality Alerts.

## Security

Three groups: **QC Inspector** (sampling + results, no release),
**QC Laboratory Technician** (lab results + attachments), **QC Manager**
(configure, approve, hold, reject). Access is enforced with `ir.access` ACLs
and record rules (assigned/team scoping for inspectors, lab scoping for
technicians, full access for managers, multi‑company rules on every model).

## Tests

```bash
odoo-bin -d qctest -i cafe_qc --test-enable --test-tags /cafe_qc \
  --stop-after-init --addons-path=/path/to/addons,/path/to/custom_addons
```

Covered: QCP matching/conflicts, spec freezing/versioning, sampling
calculations, sample generation, measurement/selection evaluation, pass/fail
acceptance, approval blocking, manager‑only approval, historical protection,
stock release/quarantine, manual‑move protection, idempotency, three‑step
purchase receipt, manufacturing routing to QC Hold, and two‑step delivery
blocking. All tests pass on a clean database.

## Hackathon demonstration procedure

1. Fresh DB, install `cafe_qc`, run `module force-demo`.
2. **Quality Control ▸ Configuration** — show Weight/Smell/Size/Packaging/
   Acidity tests, the approved *Bread Finished Product* spec, the 8‑sample plan
   (0 critical / 0 major / 1 minor) and the Bread QCPs.
3. **Quality Control ▸ Dashboard** and the warehouse QC configuration.
4. Manufacturing: create an MO for Bread (480, lot `BREAD-001`), confirm and
   Mark Done → goods appear in **WH/Quality Control** and an inspection is
   generated. Generate samples, enter values (leave one *Weak* smell to show the
   allowed minor defect), Submit, then Approve as manager → 480 land in
   **WH/Stock** with a visible stock move.
5. Failure path: repeat with a *Bad* smell → evaluation FAIL, approval blocked;
   Hold or Reject → goods move to **WH/Quarantine** and a quality alert opens.
6. Incoming milk: receive MILK-001 (pass) and MILK-002 (reject) on a 3‑step
   receipt to show independent lot acceptance/rejection and quarantine.
7. Delivery: sell 200 breads, validate the pick → inspection is generated in
   **WH/Output**; try to validate the shipment (blocked); approve → delivery
   succeeds.
8. **Product ▸ Quality** tab: inspection history, samples, laboratory results
   and alerts, all opening the real QC records.

## Implemented features

- Configurable tests, specifications (versioned + frozen), sampling plans with
  acceptance rules, teams and quality control points.
- Automatic, idempotent inspection creation from purchase, manufacturing and
  delivery events, linked to the real Odoo documents, product and lot.
- Sample generation and per‑sample frozen test entries; automatic Pass/Fail and
  severity; retesting that preserves history.
- Two‑level batch evaluation (per test, then defective sample units per
  severity vs. acceptance rules).
- Manager approval workflow with server‑side blocking, hold, reject, alerts,
  chatter and activities.
- QC Hold + Quarantine locations and authorised stock dispositions; no direct
  quant writes.
- Purchase / Manufacturing / Delivery integration and delivery blocking.
- Product Quality tab and smart buttons.
- Three groups with ACLs and record rules; multi‑company rules; automated tests.
- Realistic demo data.

## Known limitations (MVP)

- Periodic frequency is an **event counter** ("every N events"), not a
  time‑based schedule. Random decisions are persisted per event.
- Partial acceptance within a single lot requires full screening; the MVP
  supports **independent lot acceptance/rejection** (as required).
- Advanced expanded sampling, Certificate of Analysis PDF, supplier scoring,
  CAPA and downstream recall analytics are P1 and not implemented.
- No POS frontend validation (would live in a separate `cafe_qc_pos` addon).
- Odoo 20's core demo loader can raise an unrelated error in another module's
  dataset during `module force-demo`; the `cafe_qc` dataset still loads.

## Development log

- Verified Odoo 20 API against installed source (no v16–19 assumptions):
  `stock.move._action_done`, `mrp.production` finished moves, `stock.picking`
  validation, `stock.warehouse.wh_qc_stock_loc_id`, `stock.reference`
  (replacing `procurement.group`), `stock.move.reference` (replacing `name`),
  `stock.move.uom_id` (replacing `product_uom`), `movement` code field
  `picking_code`, `res.users.group_ids`, `ir.access` (replacing
  `ir.model.access.csv` + `ir.rule`) and `models.Constraint`.
- Design decisions and risks are recorded in `PLAN.md`.
