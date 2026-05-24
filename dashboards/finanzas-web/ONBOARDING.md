# Finanzas Dashboard Onboarding

## Project Purpose

This project is a personal finance CFO dashboard for Diego. It reads a local Excel workbook, exports selected workbook data into JSON, and renders a browser dashboard with KPIs, charts, debt visibility, anomaly detection, and decision prompts.

The dashboard itself is static HTML/CSS/JavaScript. Python scripts handle local data extraction, refresh, ingestion, dedupe, and integrity checks.

## Local Paths

- Dashboard repo: `~/Library/CloudStorage/OneDrive-Personal/Documentos/finanzas-dashboard`
- Source workbook: `~/Library/CloudStorage/OneDrive-Personal/Documentos/Finanzas_Personales_2026.xlsx`
- Dashboard dataset: `data/transacciones.json`
- Decision rules: `data/decision_rules.json`
- Integrity report: `data/integrity_report.json`
- Nu PDF cache default: `~/.hermes/document_cache`

Several scripts currently use absolute paths tied to Diego's machine. Treat this project as a local personal-ops tool unless those paths are parameterized.

## Quick Start

1. Create and activate a virtual environment:

   ```bash
   cd ~/Library/CloudStorage/OneDrive-Personal/Documentos/finanzas-dashboard
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   ```

2. Start the local dashboard server:

   ```bash
   python3 scripts/dashboard_server.py --port 8787
   ```

3. Open the dashboard:

   ```text
   http://localhost:8787
   ```

The server exposes `POST /refresh`. The dashboard's `Actualizar` button calls that endpoint, which runs `scripts/export_excel_to_json.py` and then reloads `data/transacciones.json`.

If the dashboard is served through a basic static server, `Actualizar` cannot run the Excel export. In that mode it only reloads the existing JSON and shows a fallback warning.

## Runtime Dependencies

- Python 3
- `openpyxl` for workbook read/write
- `PyMuPDF` (`fitz`) for Nu PDF parsing
- Browser access to Chart.js CDN from `index.html`
- Browser access to Google Fonts from `index.html`

The frontend has no npm package manager or build step.

## Architecture

### Frontend

- `index.html` defines the dashboard layout, filter controls, KPI panels, chart canvases, and transaction table.
- `styles.css` contains the visual system and responsive layout.
- `app.js` owns all client behavior:
  - loads `data/decision_rules.json`
  - loads `data/transacciones.json`
  - hydrates filters
  - calculates KPIs and CFO insights
  - renders Chart.js charts
  - renders debts, risk cockpit, anomalies, monthly P&L, and the transaction table
  - calls `POST /refresh` when the user clicks `Actualizar`
  - supports privacy mode via `localStorage`

### Local Server

- `scripts/dashboard_server.py` serves the repo root and implements `POST /refresh`.
- `POST /refresh` runs `scripts/export_excel_to_json.py` with the active Python interpreter.
- The server does not mutate the Excel workbook directly. It only invokes the exporter.

### Data Pipeline

- `scripts/export_excel_to_json.py`
  - Reads workbook sheets `Transacciones` and `Deudas`.
  - Writes `data/transacciones.json`.
  - Skips malformed transaction rows missing date, description, type, or amount.

- `scripts/finance_integrity_audit.py`
  - Reads workbook catalogs and transaction rows.
  - Reports missing required fields, invalid types/categories, zero/negative amounts, outlier dates, and duplicate candidates.
  - Can write `data/integrity_report.json` with `--out-json`.

- `scripts/finance_dedupe.py`
  - Removes duplicate transaction rows by strict or `strict_cfo` keys.
  - Creates a timestamped workbook backup before writing changes.
  - Repairs table and autofilter refs after row deletion.

- `scripts/ingest_nu_account_pdfs.py`
  - Scans Nu account PDFs from the default document cache.
  - Parses movement rows, classifies them, and appends new workbook transactions.
  - Uses `data/nu_ingest_state.json` to avoid reprocessing events.
  - Creates a timestamped workbook backup before writing changes.

## Data Contract

`data/transacciones.json` is the frontend contract.

Top-level fields used by `app.js`:

- `source_file`: absolute workbook path shown in the header
- `generated_at`: export timestamp shown in the header
- `count`: transaction count shown in the header
- `records`: transaction array consumed by filters, KPIs, charts, insights, anomalies, and table
- `debts`: active debt array consumed by debt panels and decision actions
- `debt_total`: active debt total shown in the header

Each transaction record should include:

- `fecha`: ISO date string
- `descripcion`: display/search text
- `categoria`: category filter and expense grouping
- `tipo`: income/expense/adjustment classification
- `monto`: positive numeric amount
- `metodo_pago`: payment method filter and chart grouping
- `notas`: auxiliary provenance text
- `tipo_flujo`: operational/investment/debt/internal-transfer semantics

Each debt record should include:

- `deuda`
- `institucion`
- `saldo_inicial`
- `saldo_actual`
- `tasa_anual`
- `pago_minimo`
- `fecha_fin_estimada`
- `notas`

## Metric Dictionary

Use these definitions as the canonical source for analysis, dashboard KPIs, and decision rules:

| Metric | Include | Exclude |
|---|---|---|
| Operational income | `tipo_flujo = Ingreso real` | `Ingreso no operativo`, investment sales/withdrawals, transfers, adjustments |
| Operational expense | `tipo_flujo = Gasto` with ordinary spending categories | `Deudas / Créditos`, `Ahorro / Inversión`, transfers, adjustments |
| Debt payment | `tipo_flujo = Deuda` or debt category/type records | Debt-related `Ajuste` rows until they are reviewed and explicitly recoded |
| Investment flow | `tipo_flujo = Inversión`, investment buy/sell/withdrawal, `Ahorro / Inversión` | Operating expenses and debt payments |
| Internal transfer | `tipo_flujo = Transferencia interna` | Income and expense KPIs |
| Adjustment | `tipo = Ajuste` or `tipo_flujo = Ajuste` | Operating cashflow unless explicitly recoded |

KPI definitions:

- Income means operational income.
- Expense means operational expense.
- Net operating cashflow means operational income minus operational expense.
- Savings rate means net operating cashflow divided by operational income.
- Burn means the trailing complete-month operational expense average.
- Debt pressure means active debt balance divided by trailing complete-month operational income, with minimum-payment load displayed separately.
- Leak score means controllable operational expense concentration and recurrence, excluding debt, investments, transfers, and adjustments.

## Common Commands

Run the dashboard:

```bash
python3 scripts/dashboard_server.py --port 8787
```

Refresh JSON from Excel:

```bash
python3 scripts/export_excel_to_json.py
```

Audit workbook integrity:

```bash
python3 scripts/finance_integrity_audit.py --out-json data/integrity_report.json
```

Preview dedupe:

```bash
python3 scripts/finance_dedupe.py --mode strict_cfo --dry-run
```

Apply dedupe:

```bash
python3 scripts/finance_dedupe.py --mode strict_cfo
```

Preview Nu PDF ingestion:

```bash
python3 scripts/ingest_nu_account_pdfs.py --dry-run
```

Apply Nu PDF ingestion:

```bash
python3 scripts/ingest_nu_account_pdfs.py
```

## Safe Operating Rules

- Close Excel before running scripts that write to the workbook.
- Run `--dry-run` first for ingestion and dedupe scripts.
- Do not edit `data/transacciones.json` by hand for source-of-truth changes. Change the Excel workbook or exporter instead.
- After modifying workbook data, run the exporter and reload the dashboard.
- After changing ingestion/dedupe logic, run the integrity audit.
- Keep backups generated by write scripts until the dashboard and workbook have been checked.
- Treat `data/transacciones.json` as sensitive financial data.

## Where To Change Things

- Dashboard copy/layout: `index.html`
- Styling and responsive behavior: `styles.css`
- KPI, chart, insight, filter, privacy, and refresh behavior: `app.js`
- Decision thresholds and cut suggestions: `data/decision_rules.json`
- Excel-to-dashboard fields: `scripts/export_excel_to_json.py`
- Workbook quality checks: `scripts/finance_integrity_audit.py`
- Duplicate-removal rules: `scripts/finance_dedupe.py`
- Nu account PDF parsing/classification: `scripts/ingest_nu_account_pdfs.py`

## Current State Notes

- The repo has no git metadata in this workspace.
- There is no automated frontend test suite.
- `data/transacciones.json` currently contains exported financial data and should be handled as private.
- The latest checked-in integrity report shows no missing required fields, invalid types, invalid categories, zero amounts, outlier dates, or strict duplicate groups. It does show two negative amount rows and seven semantic duplicate candidates.
- The browser dashboard depends on external CDN/font requests, so fully offline usage may need local vendoring of Chart.js and fonts.
