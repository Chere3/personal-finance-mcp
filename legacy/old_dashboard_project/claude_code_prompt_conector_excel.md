# Prompt para Claude Code — Conector directo Dashboard ↔ Excel

```
Trabaja en el repo `~/Library/CloudStorage/OneDrive-Personal/Documentos/finanzas-dashboard`.

## Contexto
Tengo un dashboard web (HTML/JS) en este repo que lee `data/transacciones.json`,
generado por `scripts/export_excel_to_json.py` a partir del Excel
`Finanzas_Personales_2026.xlsx`.

El Excel canónico (fuente de verdad) vive en:
  `~/Library/CloudStorage/OneDrive-Personal/Documentos/Finanzas_Personales_2026.xlsx`
Esa es la ruta que los scripts ya tienen hardcodeada y NO se debe cambiar.
Cualquier otra copia (p.ej. en `~/Documents/Claude/Projects/Dashboard finanzas/`)
es secundaria — el conector debe leer SIEMPRE de OneDrive.

El problema actual: el JSON solo se regenera cuando el usuario aprieta
"Recargar datos". Si edito el Excel en OneDrive y refresco el navegador, el
dashboard sigue mostrando datos viejos hasta que pulse el botón.

Los scripts relevantes son:
- `scripts/export_excel_to_json.py` — exporta Transacciones + Deudas a JSON.
- `scripts/dashboard_server.py` — servidor HTTP con endpoint `POST /refresh`.
- `scripts/finance_integrity_audit.py` — auditoría (no tocar, solo referencia).
- `app.js` — front; consume `data/transacciones.json`.

## Objetivo
Hacer que el dashboard refleje el Excel automáticamente, sin pedirle al usuario
que apriete botones, y dejando el path del Excel configurable.

## Requisitos funcionales
1. **Path configurable, pero default = OneDrive.** Lee la ruta del Excel en
   este orden de prioridad:
   (a) flag `--xlsx` al `dashboard_server.py` y a `export_excel_to_json.py`,
   (b) variable de entorno `FINANZAS_XLSX`,
   (c) archivo `config.json` en el repo (key `xlsx_path`),
   (d) **default fijo** =
       `~/Library/CloudStorage/OneDrive-Personal/Documentos/Finanzas_Personales_2026.xlsx`.
   No cambies el default a otra carpeta — el Excel real vive en OneDrive y
   ahí debe quedarse. Si el path resuelto no existe, log + error claro, no
   fallback silencioso a otra ubicación.

2. **Auto-refresh por mtime.** En `dashboard_server.py`:
   - En cada request a `GET /data/transacciones.json` (o a un nuevo endpoint
     `GET /api/transacciones`), compara `mtime(xlsx)` vs `mtime(json)`.
   - Si el Excel es más nuevo, regenera el JSON antes de servirlo.
   - Maneja el caso "Excel abierto" (lock file `.~lock.*` o `~$*.xlsx`): si
     openpyxl falla por lock, sirve el JSON anterior y agrega un header
     `X-Finanzas-Stale: true` con el delta de minutos. No reventar.

3. **Endpoint nuevo `GET /api/finanzas/status`** que devuelva JSON con:
   `{ xlsx_path, xlsx_mtime, json_mtime, stale_seconds, last_refresh_ok, last_error }`.
   Útil para que el front muestre un badge "datos al día" / "Excel abierto, último
   refresh hace Xm".

4. **Badge en el front.** En `app.js` / `index.html`, agrega un indicador
   pequeño al lado del título que consuma `/api/finanzas/status` cada 30s y
   muestre verde/ámbar/rojo según `stale_seconds`. Sin sobrediseñar — un punto
   de color y tooltip basta.

5. **Mantén el botón "Recargar datos" funcionando** como override manual.

## Restricciones
- **No modificar el Excel.** Solo lectura con `openpyxl(data_only=True)`.
  El Excel canónico está en OneDrive y nada de este conector debe abrirlo
  para escritura.
- Backup automático del JSON anterior a `data/.transacciones.json.bak` antes de
  sobreescribir, por si la nueva exportación sale corrupta.
- No agregar dependencias nuevas (`openpyxl` ya está; usa `watchdog` solo si
  encuentras un caso donde mtime-polling no funcione — el polling on-request
  debería ser suficiente).
- Compatibilidad: el JSON debe mantener exactamente el mismo shape que hoy
  (keys: `source_file`, `generated_at`, `sheet`, `headers`, `count`, `records`,
  `debt_sheet`, `debt_count`, `debt_total`, `debts`, `integrity_counts`).
  El front depende de eso.
- El servidor sigue corriendo en `--port 8787` por default.

## Verificación (haz esto antes de cerrar)
1. Corre `python3 scripts/dashboard_server.py --port 8787` y verifica en log
   que imprime el `xlsx_path` resuelto.
2. Pega un `touch` al Excel y haz GET a `/api/transacciones`. El JSON debe
   regenerarse. Confírmalo viendo el `generated_at`.
3. Abre el Excel en LibreOffice/Excel (deja el lock activo) y vuelve a hacer
   GET. Debe servir el JSON viejo con header `X-Finanzas-Stale: true`, no
   crashear.
4. Cambia `FINANZAS_XLSX` a una ruta inexistente y comprueba que
   `/api/finanzas/status` reporta `last_error` con mensaje claro en lugar de
   500.
5. Verifica que el conteo de filas en `/api/transacciones` coincide con
   `len(records)` del JSON anterior +/- los cambios reales del Excel.
6. Sin tests automatizados nuevos a menos que ya exista una carpeta `tests/`.

## Entregable
- Diff aplicado en el repo, con commit message claro (un commit por
  responsabilidad: "path config", "auto-refresh on mtime", "status endpoint",
  "front badge").
- Un párrafo al final resumiendo qué cambió y cómo correrlo.
```

## Notas para ti

- Si Claude Code te pregunta entre `watchdog` y polling, polling-on-request es lo correcto: el dashboard no es de alta concurrencia y evita una dependencia y un thread extra.
- Si quieres que también unifique el path en `finance_dedupe.py`, `finance_integrity_audit.py` e `ingest_nu_account_pdfs.py` (que hoy también tienen OneDrive hardcodeado), agrégalo como punto 6 al final del prompt.
- Cuando termine, corre tú mismo el botón "Recargar datos" una vez para validar que la auditoría que te hice arriba (1,116 filas, 27 categorías inválidas, etc.) se refleja en el dashboard.