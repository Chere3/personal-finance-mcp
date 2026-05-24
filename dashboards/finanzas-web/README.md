Dashboard Finanzas Personales (HTML)

Qué es
- Dashboard web (HTML/CSS/JS) conectado al Excel `Finanzas_Personales_2026.xlsx`.
- No modifica tu Excel al visualizar; solo lo lee y exporta a JSON para consumo web.
- Onboarding técnico completo: `ONBOARDING.md`.

Estructura
- `index.html` -> interfaz
- `styles.css` -> estilos
- `app.js` -> lógica de filtros, KPIs y gráficas
- `scripts/export_excel_to_json.py` -> exporta hoja `Transacciones` (+ `Deudas`) a `data/transacciones.json`
- `data/transacciones.json` -> dataset consumido por el dashboard
- `data/decision_rules.json` -> reglas configurables para "Decisiones hoy" y "Top fugas" (umbrales, pesos y recortes sugeridos)

Cómo usar
1) Levantar servidor local con refresh automático desde Excel
   cd ~/Library/CloudStorage/OneDrive-Personal/Documentos/finanzas-dashboard
   python3 scripts/dashboard_server.py --port 8787

2) Abrir en navegador
   http://localhost:8787

Botón “Recargar datos” (ahora sí automático)
- Al hacer click, el dashboard ejecuta `scripts/export_excel_to_json.py` vía `POST /refresh`
- Luego recarga `data/transacciones.json` y pinta los datos más recientes del Excel

Fallback
- Si se sirve con `python3 -m http.server` (sin endpoint `/refresh`), el botón solo recarga el JSON existente.

Pipeline de datos (integridad / best practices)
- Auditoría integral:
  python3 scripts/finance_integrity_audit.py --out-json data/integrity_report.json
- Dedupe conservador (sin romper trazabilidad):
  python3 scripts/finance_dedupe.py --mode strict_cfo --dry-run
  python3 scripts/finance_dedupe.py --mode strict_cfo
- Ingesta idempotente de estados de cuenta Nu (movimientos en cuenta):
  python3 scripts/ingest_nu_account_pdfs.py --dry-run
  python3 scripts/ingest_nu_account_pdfs.py

Buenas prácticas implementadas
- Filtros por año/mes/tipo/categoría/método + búsqueda textual.
- KPIs claros: ingresos, gastos, neto operativo y % ahorro.
- Visualización doble: tendencia mensual y top categorías.
- Tabla con orden reciente primero.
- UI legible (contraste alto, layout responsive, labels explícitas).
- Cada script de ingesta/dedupe usa backup previo + refs de tabla/filtro alineadas para evitar corrupción de Excel.
