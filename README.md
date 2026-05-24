# finanzas-claude

Sistema personal de finanzas con MCP server para Claude Desktop, skill para Claude Code, dashboard web y utilidades de ingesta/auditoría.

**Source of truth:** un Excel local (no incluido en este repo) con la columna de transacciones, deudas, cajitas, metas y KPIs quincenales. El resto son herramientas que leen, escriben, agregan o visualizan ese Excel.

## Arquitectura

```
finanzas-claude/
├── mcp_server/                # MCP server (stdio) para Claude Desktop
│   └── server.py              # 18 tools (read+write+sync)
│
├── scripts/                   # Pipeline core
│   └── sync_excel_to_db.py    # xlsx → SQLite (normalizado)
│
├── skill/finanzas-diego/      # Skill markdown (Claude Code)
│   └── SKILL.md               # Operating mode: perfil + taxonomía + flujos
│
├── dashboards/
│   └── finanzas-web/          # Dashboard HTML/JS (server local en :8787)
│       ├── index.html
│       ├── app.js
│       ├── styles.css
│       └── scripts/
│           ├── dashboard_server.py        # HTTP server con /refresh
│           ├── export_excel_to_json.py    # xlsx → transacciones.json
│           ├── finance_integrity_audit.py # auditoría
│           ├── finance_dedupe.py
│           └── ingest_nu_account_pdfs.py  # parser PDFs Nu
│
├── integrations/
│   └── notion/                # Sync mensual a Notion (opcional)
│       ├── notion_finance_sync.py
│       └── sync_finanzas_notion.py
│
├── services/launchd/          # Templates de LaunchAgents macOS
│   ├── com.diego.finanzas-dashboard.plist.template
│   ├── ai.hermes.dashboard.plist.template
│   └── start-finanzas-dashboard.sh.template
│
├── legacy/                    # Versiones anteriores (referencia)
│   ├── jita_dashboard_v2.py
│   └── old_dashboard_project/
│
├── data/                      # SQLite (en .gitignore)
├── backups/                   # Backups pre-write (en .gitignore)
├── requirements.txt
├── .env.example               # Copia a .env y rellena
└── .gitignore
```

## Setup

```bash
git clone <repo-url>
cd finanzas-claude
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env  # edita con tus paths/keys
python scripts/sync_excel_to_db.py
```

## Activar MCP en Claude Desktop

Edita `~/Library/Application Support/Claude/claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "finanzas-diego": {
      "command": "/path/to/finanzas-claude/.venv/bin/python",
      "args": ["/path/to/finanzas-claude/mcp_server/server.py"],
      "env": {}
    }
  }
}
```

Reinicia Claude Desktop. Verifica con: "muéstrame las tools de finanzas-diego" (18 tools).

## Activar Skill en Claude Code

```bash
ln -s "$(pwd)/skill/finanzas-diego" ~/.claude/skills/finanzas-diego
```

## Dashboards

### Dashboard web local (puerto 8787)

```bash
cd dashboards/finanzas-web
python scripts/dashboard_server.py
open http://localhost:8787
```

O instala como LaunchAgent (ver `services/launchd/README.md`).

## MCP tools (18 total)

### Lectura (14)
`db_status`, `profile`, `summary(period)`, `transactions(filtros)`, `category_breakdown(period)`, `deudas`, `cajitas`, `metas`, `kpis_quincenales`, `cierre_mensual`, `recurring_expenses`, `cash_flow_forecast(months)`, `top_merchants(period)`, `query_sql(sql)`.

### Escritura (4) — con backup automático pre-cambio
`sync_now`, `add_transaction`, `add_transactions_batch`, `update_transaction`.

## Pipeline de ingesta de PDFs

`dashboards/finanzas-web/scripts/ingest_nu_account_pdfs.py` parsea estados de cuenta de Nu y agrega transacciones al xlsx. Acepta env vars `NU_PDF_DIR` y `NU_STATE_FILE`.

## Auditoría de integridad

```bash
python dashboards/finanzas-web/scripts/finance_integrity_audit.py
```

Reporta: duplicados estrictos/semánticos, categorías fuera de catálogo, drift entre Excel y JSON exportado, concentración por categoría, fechas atípicas.

## Privacidad

Este repo NO contiene datos personales:
- ❌ Excel ni SQLite con transacciones
- ❌ Backups del xlsx
- ❌ JSON exportados (transacciones.json)
- ❌ PDFs de bancos
- ❌ Secrets/API keys

Ver `.gitignore` para la lista completa.

## Stack

- **Python 3.11+** con openpyxl, mcp[cli], requests
- **SQLite** como cache normalizado
- **HTML/JS vanilla** para el dashboard (sin frameworks)
- **MCP** (Model Context Protocol) para Claude Desktop
- **macOS LaunchAgents** para servicios persistentes

## Licencia

Personal use only.
