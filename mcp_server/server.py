"""
MCP server: Finanzas Diego.

Expone las finanzas personales de Diego (Excel sincronizado a SQLite) a Claude
Desktop via stdio. Read tools computan sobre la tabla `transacciones` (source
of truth); write tools modifican el xlsx y refrescan la DB con backup
automático pre-cambio.

Lanzado por Claude Desktop según `claude_desktop_config.json`.
"""
from __future__ import annotations

import json
import shutil
import sqlite3
import sys
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Optional

from mcp.server.fastmcp import FastMCP

# ---------- Paths ----------
PROJECT_ROOT = Path(__file__).resolve().parent.parent
DB_PATH = PROJECT_ROOT / "data" / "finanzas.db"
BACKUP_DIR = PROJECT_ROOT / "backups"
import os as _os
XLSX_PATH = Path(_os.environ.get(
    "FINANZAS_XLSX",
    str(Path.home() / "Library/CloudStorage/OneDrive-Personal/Documentos/Finanzas_Personales_2026.xlsx"),
))
SCRIPTS_DIR = PROJECT_ROOT / "scripts"

# Permite ejecutar el sync sin invocar python externo
sys.path.insert(0, str(SCRIPTS_DIR))
import sync_excel_to_db as sync_mod  # type: ignore  # noqa: E402

mcp = FastMCP("finanzas-diego")


# ---------- Helpers ----------
def _conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _rows(cur) -> list[dict]:
    return [dict(r) for r in cur.fetchall()]


def _parse_period(period: str) -> tuple[str, str]:
    """
    'YYYY-MM' → primer y último día del mes.
    'YYYY' → 01-ene .. 31-dic.
    'YYYY-Qn' → trimestre.
    'YTD' → 01-ene-año-actual hasta hoy.
    'last_30d' / 'last_90d' → últimos N días.
    """
    today = date.today()
    period = period.strip()
    if period.upper() == "YTD":
        return f"{today.year}-01-01", today.isoformat()
    if period.startswith("last_") and period.endswith("d"):
        n = int(period[5:-1])
        start = today - timedelta(days=n)
        return start.isoformat(), today.isoformat()
    if "Q" in period.upper():
        year, q = period.upper().split("-Q")
        y = int(year)
        q = int(q)
        months = {1: (1, 3), 2: (4, 6), 3: (7, 9), 4: (10, 12)}
        m1, m2 = months[q]
        end_day = 31 if m2 in (3, 12) else 30
        return f"{y}-{m1:02d}-01", f"{y}-{m2:02d}-{end_day:02d}"
    if len(period) == 7 and period[4] == "-":
        y, m = period.split("-")
        y, m = int(y), int(m)
        if m == 12:
            end = date(y + 1, 1, 1) - timedelta(days=1)
        else:
            end = date(y, m + 1, 1) - timedelta(days=1)
        return f"{y}-{m:02d}-01", end.isoformat()
    if len(period) == 4:
        y = int(period)
        return f"{y}-01-01", f"{y}-12-31"
    raise ValueError(f"Período no reconocido: {period!r}")


def _check_stale() -> dict:
    return sync_mod.check_staleness(DB_PATH, XLSX_PATH)


# ===========================================================================
# READ TOOLS
# ===========================================================================
@mcp.tool()
def db_status() -> dict:
    """
    Estado del sync: cuándo fue la última sincronización, si el xlsx cambió
    desde entonces, conteos de filas por tabla. Úsalo al inicio de cada
    sesión y antes de cualquier análisis importante.
    """
    status = _check_stale()
    counts = {}
    if DB_PATH.exists():
        conn = _conn()
        cur = conn.cursor()
        for tbl in [
            "transacciones","deudas","metas_ahorro","tracker_ahorro_mensual",
            "saldo_cajitas","cierre_mensual","kpis_quincenales","resumen_anual",
            "catalogo",
        ]:
            try:
                cur.execute(f"SELECT COUNT(*) AS n FROM {tbl}")
                counts[tbl] = cur.fetchone()["n"]
            except sqlite3.OperationalError:
                counts[tbl] = None
        conn.close()
    return {
        "sync_status": status,
        "row_counts": counts,
        "db_path": str(DB_PATH),
        "xlsx_path": str(XLSX_PATH),
        "today": date.today().isoformat(),
    }


@mcp.tool()
def profile() -> dict:
    """
    Perfil financiero de Diego: cuentas activas, deudas, cajitas, metas,
    catálogos canon (categorías, métodos), última fecha de movimiento.
    Llama esto al inicio para tener contexto antes de planear.
    """
    conn = _conn()
    cur = conn.cursor()

    cur.execute("SELECT MAX(fecha) AS last FROM transacciones")
    last_tx = cur.fetchone()["last"]

    cur.execute("SELECT * FROM deudas ORDER BY saldo_actual DESC")
    deudas = _rows(cur)

    cur.execute("SELECT * FROM saldo_cajitas")
    cajitas = _rows(cur)

    cur.execute("SELECT * FROM metas_ahorro")
    metas = _rows(cur)

    cur.execute("SELECT tipo, valor FROM catalogo ORDER BY tipo, orden")
    catalogo = defaultdict(list)
    for r in cur.fetchall():
        catalogo[r["tipo"]].append(r["valor"])

    # Métodos de pago usados realmente (con conteo)
    cur.execute(
        """SELECT metodo_pago, COUNT(*) n FROM transacciones
        WHERE metodo_pago IS NOT NULL GROUP BY metodo_pago ORDER BY n DESC"""
    )
    metodos_usados = _rows(cur)

    conn.close()
    return {
        "today": date.today().isoformat(),
        "ultima_transaccion": last_tx,
        "deudas_activas": [d for d in deudas if d.get("saldo_actual") and d["saldo_actual"] > 0],
        "cajitas": cajitas,
        "metas": metas,
        "metodos_usados": metodos_usados,
        "catalogos_canon": dict(catalogo),
    }


@mcp.tool()
def summary(period: str) -> dict:
    """
    Resumen ingresos/gastos/ahorro de un periodo.
    period: 'YYYY-MM' (ej '2026-05'), 'YYYY' (año), 'YYYY-Qn' (trimestre),
    'YTD', 'last_30d', 'last_90d'.
    """
    start, end = _parse_period(period)
    conn = _conn()
    cur = conn.cursor()
    cur.execute(
        """SELECT tipo, tipo_flujo,
                  COUNT(*) AS n,
                  ROUND(SUM(monto),2) AS total
           FROM transacciones
           WHERE fecha BETWEEN ? AND ?
           GROUP BY tipo, tipo_flujo
           ORDER BY tipo, tipo_flujo""",
        (start, end),
    )
    breakdown = _rows(cur)

    def _sum(where_clause, params=()):
        cur.execute(
            f"SELECT ROUND(SUM(monto),2) AS s FROM transacciones WHERE fecha BETWEEN ? AND ? AND {where_clause}",
            (start, end, *params),
        )
        return cur.fetchone()["s"] or 0

    ingresos = _sum("tipo = 'Ingreso'")
    gastos = _sum("tipo = 'Gasto'")
    pagos_deuda = _sum("tipo = 'Pago'")
    inversion = _sum("tipo = 'Inversión'")
    retiro_inv = _sum("tipo = 'Retiro inversión'")

    cur.execute(
        "SELECT MIN(fecha) AS first, MAX(fecha) AS last, COUNT(*) AS n FROM transacciones WHERE fecha BETWEEN ? AND ?",
        (start, end),
    )
    rng = dict(cur.fetchone())
    conn.close()
    flujo_neto_externo = ingresos - gastos - pagos_deuda
    return {
        "period": period,
        "range": {"start": start, "end": end, "tx_count": rng["n"], "first_tx": rng["first"], "last_tx": rng["last"]},
        "totales": {
            "ingresos": ingresos,
            "gastos": gastos,
            "pagos_deuda": pagos_deuda,
            "inversion": inversion,
            "retiro_inversion": retiro_inv,
            "flujo_neto_externo": flujo_neto_externo,
            "saving_rate_pct": round(100 * (ingresos - gastos) / ingresos, 1) if ingresos else None,
        },
        "breakdown_por_tipo_flujo": breakdown,
    }


@mcp.tool()
def transactions(
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    categoria: Optional[str] = None,
    tipo: Optional[str] = None,
    tipo_flujo: Optional[str] = None,
    metodo_pago: Optional[str] = None,
    descripcion_contains: Optional[str] = None,
    deuda: Optional[str] = None,
    cajita: Optional[str] = None,
    min_monto: Optional[float] = None,
    max_monto: Optional[float] = None,
    limit: int = 200,
    order: str = "fecha_desc",
) -> dict:
    """
    Busca transacciones con filtros. Útil para: encontrar movimientos
    específicos, auditar una categoría, verificar duplicados, listar
    actividad reciente.

    order: 'fecha_desc' (default), 'fecha_asc', 'monto_desc', 'monto_asc'.
    Para evitar floods, ajusta `limit`.
    """
    where, params = [], []
    if date_from:
        where.append("fecha >= ?"); params.append(date_from)
    if date_to:
        where.append("fecha <= ?"); params.append(date_to)
    if categoria:
        where.append("categoria = ?"); params.append(categoria)
    if tipo:
        where.append("tipo = ?"); params.append(tipo)
    if tipo_flujo:
        where.append("tipo_flujo = ?"); params.append(tipo_flujo)
    if metodo_pago:
        where.append("metodo_pago = ?"); params.append(metodo_pago)
    if descripcion_contains:
        where.append("LOWER(descripcion) LIKE ?")
        params.append(f"%{descripcion_contains.lower()}%")
    if deuda:
        where.append("deuda_asociada = ?"); params.append(deuda)
    if cajita:
        where.append("cajita_asociada = ?"); params.append(cajita)
    if min_monto is not None:
        where.append("monto >= ?"); params.append(min_monto)
    if max_monto is not None:
        where.append("monto <= ?"); params.append(max_monto)
    w = " AND ".join(where) if where else "1=1"

    order_map = {
        "fecha_desc": "fecha DESC, id DESC",
        "fecha_asc": "fecha ASC, id ASC",
        "monto_desc": "monto DESC",
        "monto_asc": "monto ASC",
    }
    order_sql = order_map.get(order, "fecha DESC, id DESC")

    conn = _conn()
    cur = conn.cursor()
    cur.execute(f"SELECT COUNT(*) AS n FROM transacciones WHERE {w}", params)
    total = cur.fetchone()["n"]
    cur.execute(
        f"""SELECT id, fecha, descripcion, categoria, tipo, monto, metodo_pago,
                   tipo_flujo, deuda_asociada, cajita_asociada, notas
            FROM transacciones WHERE {w} ORDER BY {order_sql} LIMIT ?""",
        (*params, limit),
    )
    items = _rows(cur)
    cur.execute(
        f"SELECT ROUND(SUM(monto),2) AS total FROM transacciones WHERE {w}", params
    )
    sum_all = cur.fetchone()["total"]
    conn.close()
    return {"total_matches": total, "sum_total": sum_all, "returned": len(items), "items": items}


@mcp.tool()
def category_breakdown(period: str, tipo: str = "Gasto") -> dict:
    """
    Desglose por categoría dentro de un periodo. `tipo` típicamente 'Gasto'
    o 'Ingreso'. Devuelve ordenado por monto desc con % del total.
    """
    start, end = _parse_period(period)
    conn = _conn()
    cur = conn.cursor()
    cur.execute(
        """SELECT categoria, COUNT(*) AS n, ROUND(SUM(monto),2) AS total
           FROM transacciones
           WHERE fecha BETWEEN ? AND ? AND tipo = ?
           GROUP BY categoria ORDER BY total DESC""",
        (start, end, tipo),
    )
    items = _rows(cur)
    total_general = sum(i["total"] or 0 for i in items)
    for i in items:
        i["pct"] = round(100 * (i["total"] or 0) / total_general, 1) if total_general else 0
    conn.close()
    return {
        "period": period,
        "tipo": tipo,
        "range": {"start": start, "end": end},
        "total_general": round(total_general, 2),
        "categorias": items,
    }


@mcp.tool()
def deudas() -> dict:
    """
    Estado de todas las deudas activas: saldo actual, tasa, pago mínimo,
    fecha estimada de fin. También calcula pagos hechos a cada deuda en los
    últimos 6 meses usando `deuda_asociada` o coincidencia por descripción.
    """
    conn = _conn()
    cur = conn.cursor()
    cur.execute("SELECT * FROM deudas ORDER BY saldo_actual DESC")
    activas = [d for d in _rows(cur) if d.get("saldo_actual") is not None]
    # Pagos últimos 6 meses
    six_mo_ago = (date.today() - timedelta(days=180)).isoformat()
    for d in activas:
        nombre = d["nombre"]
        cur.execute(
            """SELECT COUNT(*) AS n, ROUND(SUM(monto),2) AS total
               FROM transacciones
               WHERE tipo='Pago' AND fecha >= ? AND
                     (deuda_asociada = ? OR LOWER(descripcion) LIKE ?)""",
            (six_mo_ago, nombre, f"%{nombre.lower()}%"),
        )
        r = dict(cur.fetchone())
        d["pagos_ult_180d"] = r
    conn.close()
    return {"deudas": activas, "as_of": date.today().isoformat()}


@mcp.tool()
def cajitas() -> dict:
    """
    Saldo por cajita (snapshot Excel) + movimientos calculados desde
    Transacciones: depósitos (Inversión), retiros (Retiro inversión).
    """
    conn = _conn()
    cur = conn.cursor()
    cur.execute("SELECT * FROM saldo_cajitas")
    snapshot = _rows(cur)

    cur.execute(
        """SELECT cajita_asociada AS cajita, tipo,
                  COUNT(*) AS n, ROUND(SUM(monto),2) AS total
           FROM transacciones
           WHERE cajita_asociada IS NOT NULL
           GROUP BY cajita_asociada, tipo"""
    )
    movs_por_tipo = _rows(cur)

    # También intenta detectar movimientos por descripción (Cajita / Descongelamos / Retiraste)
    cur.execute(
        """SELECT tipo, COUNT(*) AS n, ROUND(SUM(monto),2) AS total
           FROM transacciones
           WHERE LOWER(descripcion) LIKE '%cajita%' OR LOWER(descripcion) LIKE '%descongelamos%'
           GROUP BY tipo"""
    )
    movs_por_desc = _rows(cur)

    conn.close()
    return {
        "snapshot_excel": snapshot,
        "movimientos_por_cajita_asociada": movs_por_tipo,
        "movimientos_por_descripcion_cajita": movs_por_desc,
    }


@mcp.tool()
def metas() -> dict:
    """Metas de ahorro + tracker mensual."""
    conn = _conn()
    cur = conn.cursor()
    cur.execute("SELECT * FROM metas_ahorro")
    m = _rows(cur)
    cur.execute("SELECT * FROM tracker_ahorro_mensual")
    tracker = _rows(cur)
    conn.close()
    return {"metas": m, "tracker_mensual": tracker}


@mcp.tool()
def kpis_quincenales(periodo: Optional[str] = None) -> dict:
    """
    KPIs por quincena (cortes 10 y 25). Opcional `periodo` para filtrar
    (ej '2026-05 Q1 (26-10)'); si no, devuelve todas.
    """
    conn = _conn()
    cur = conn.cursor()
    if periodo:
        cur.execute("SELECT * FROM kpis_quincenales WHERE periodo LIKE ?", (f"%{periodo}%",))
    else:
        cur.execute("SELECT * FROM kpis_quincenales ORDER BY fecha_inicio")
    rows = _rows(cur)
    conn.close()
    return {"kpis": rows}


@mcp.tool()
def cierre_mensual(mes: Optional[str] = None) -> dict:
    """
    Cierre mensual: ingreso real, gasto operativo, servicio deuda,
    inversión, transferencias internas, resultado operativo, flujo neto
    externo. `mes` opcional 'YYYY-MM'.
    """
    conn = _conn()
    cur = conn.cursor()
    if mes:
        cur.execute("SELECT * FROM cierre_mensual WHERE mes = ?", (mes,))
    else:
        cur.execute("SELECT * FROM cierre_mensual ORDER BY mes")
    rows = _rows(cur)
    conn.close()
    return {"cierre": rows}


@mcp.tool()
def recurring_expenses(min_occurrences: int = 3, lookback_months: int = 6) -> dict:
    """
    Detecta gastos recurrentes (suscripciones, servicios) buscando
    descripciones que se repiten N+ veces con montos similares en los
    últimos M meses.
    """
    cutoff = (date.today() - timedelta(days=lookback_months * 30)).isoformat()
    conn = _conn()
    cur = conn.cursor()
    cur.execute(
        """SELECT LOWER(descripcion) AS desc_norm, COUNT(*) AS n,
                  ROUND(AVG(monto),2) AS monto_avg,
                  ROUND(MIN(monto),2) AS monto_min,
                  ROUND(MAX(monto),2) AS monto_max,
                  MAX(fecha) AS ultima_fecha,
                  MIN(fecha) AS primera_fecha
           FROM transacciones
           WHERE tipo='Gasto' AND fecha >= ? AND descripcion IS NOT NULL
           GROUP BY LOWER(descripcion)
           HAVING n >= ?
           ORDER BY n DESC, monto_avg DESC""",
        (cutoff, min_occurrences),
    )
    items = _rows(cur)
    conn.close()
    return {
        "lookback_months": lookback_months,
        "min_occurrences": min_occurrences,
        "since": cutoff,
        "recurrentes": items,
    }


@mcp.tool()
def cash_flow_forecast(months: int = 3) -> dict:
    """
    Proyección simple de cash flow basada en promedio de últimos 3 meses
    completos (ingresos, gastos, pagos deuda). NO predictor sofisticado;
    útil como baseline para planning.
    """
    today = date.today()
    # Últimos 3 meses completos
    months_data = []
    cutoff_month = today.replace(day=1) - timedelta(days=1)
    for i in range(3):
        m_end = cutoff_month
        m_start = m_end.replace(day=1)
        s = summary(m_start.strftime("%Y-%m"))
        months_data.append(s)
        cutoff_month = m_start - timedelta(days=1)

    promedio_ingresos = sum(m["totales"]["ingresos"] for m in months_data) / 3
    promedio_gastos = sum(m["totales"]["gastos"] for m in months_data) / 3
    promedio_pagos_deuda = sum(m["totales"]["pagos_deuda"] for m in months_data) / 3
    promedio_flujo = sum(m["totales"]["flujo_neto_externo"] for m in months_data) / 3

    forecast = []
    cumulative = 0
    for i in range(1, months + 1):
        next_month = (today.replace(day=1) + timedelta(days=32 * i)).replace(day=1)
        cumulative += promedio_flujo
        forecast.append(
            {
                "mes": next_month.strftime("%Y-%m"),
                "ingresos_estim": round(promedio_ingresos, 2),
                "gastos_estim": round(promedio_gastos, 2),
                "pagos_deuda_estim": round(promedio_pagos_deuda, 2),
                "flujo_neto_estim": round(promedio_flujo, 2),
                "acumulado_estim": round(cumulative, 2),
            }
        )
    return {
        "baseline_meses_usados": [m["period"] for m in months_data],
        "baseline_promedios": {
            "ingresos": round(promedio_ingresos, 2),
            "gastos": round(promedio_gastos, 2),
            "pagos_deuda": round(promedio_pagos_deuda, 2),
            "flujo_neto": round(promedio_flujo, 2),
        },
        "forecast": forecast,
        "disclaimer": "Baseline simple (mean últimos 3 meses). No considera estacionalidad ni quincenas.",
    }


@mcp.tool()
def top_merchants(period: str, tipo: str = "Gasto", limit: int = 20) -> dict:
    """Top comercios/descripciones por monto en un periodo."""
    start, end = _parse_period(period)
    conn = _conn()
    cur = conn.cursor()
    cur.execute(
        """SELECT descripcion, COUNT(*) n, ROUND(SUM(monto),2) total
           FROM transacciones
           WHERE fecha BETWEEN ? AND ? AND tipo = ?
           GROUP BY descripcion ORDER BY total DESC LIMIT ?""",
        (start, end, tipo, limit),
    )
    items = _rows(cur)
    conn.close()
    return {"period": period, "tipo": tipo, "top": items}


@mcp.tool()
def query_sql(sql: str, limit: int = 100) -> dict:
    """
    Ejecuta SQL arbitrario read-only sobre la DB (SELECT/WITH). Útil
    cuando necesitas un análisis que no encaja con las otras tools.
    Tablas: transacciones, deudas, metas_ahorro, tracker_ahorro_mensual,
    saldo_cajitas, cierre_mensual, kpis_quincenales, resumen_anual,
    catalogo, meta_sync.
    """
    sql_strip = sql.strip().lower()
    if not (sql_strip.startswith("select") or sql_strip.startswith("with")):
        return {"error": "Solo SELECT/WITH permitidos."}
    if any(kw in sql_strip for kw in ["insert", "update", "delete", "drop", "alter", "create", "attach"]):
        return {"error": "Statement parece tener mutaciones. Usa solo SELECT/WITH."}
    conn = _conn()
    cur = conn.cursor()
    try:
        cur.execute(sql)
        rows = cur.fetchmany(limit)
        cols = [d[0] for d in cur.description] if cur.description else []
        return {"columns": cols, "rows": [dict(r) for r in rows], "row_count": len(rows), "limit": limit}
    except sqlite3.Error as e:
        return {"error": str(e)}
    finally:
        conn.close()


# ===========================================================================
# WRITE TOOLS (con backup automático)
# ===========================================================================
def _backup_xlsx(reason: str) -> Path:
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    safe_reason = "".join(c if c.isalnum() else "_" for c in reason)[:40]
    target = BACKUP_DIR / f"Finanzas_backup_pre_{safe_reason}_{ts}.xlsx"
    shutil.copy(XLSX_PATH, target)
    return target


def _append_to_xlsx(rows: list[tuple]) -> dict:
    """
    rows: lista de tuplas (fecha:datetime, descripcion, categoria, tipo, monto,
    metodo, notas, tipo_flujo, deuda_asociada=None, cajita_asociada=None).
    Agrega al final de la hoja Transacciones, copia estilo de la fila previa.
    """
    from openpyxl import load_workbook as _load

    wb = _load(XLSX_PATH)
    ws = wb["Transacciones"]
    last = ws.max_row
    while last > 2 and ws.cell(row=last, column=1).value is None:
        last -= 1
    ref_row = last
    appended = []
    for offset, row_data in enumerate(rows):
        target = last + 1 + offset
        padded = list(row_data) + [None] * (10 - len(row_data))
        for col_idx, val in enumerate(padded[:10], start=1):
            ws.cell(row=target, column=col_idx, value=val)
        for col in range(1, 11):
            src = ws.cell(row=ref_row, column=col)
            tgt = ws.cell(row=target, column=col)
            if src.has_style:
                tgt.font = src.font.copy()
                tgt.fill = src.fill.copy()
                tgt.border = src.border.copy()
                tgt.alignment = src.alignment.copy()
                tgt.number_format = src.number_format
        appended.append(target)
    wb.save(XLSX_PATH)
    return {"rows_added": len(rows), "xlsx_rows": appended}


@mcp.tool()
def sync_now() -> dict:
    """
    Re-sincroniza el SQLite desde el xlsx OneDrive. Úsalo si sabes que
    cambiaste el Excel manualmente o si `db_status` reporta `stale`.
    """
    stats = sync_mod.run_sync(XLSX_PATH, DB_PATH)
    return {"synced": True, "stats": stats, "ts": datetime.now().isoformat()}


@mcp.tool()
def add_transaction(
    fecha: str,
    descripcion: str,
    categoria: str,
    tipo: str,
    monto: float,
    metodo_pago: str,
    notas: str = "",
    tipo_flujo: str = "Gasto",
    deuda_asociada: Optional[str] = None,
    cajita_asociada: Optional[str] = None,
) -> dict:
    """
    Agrega una transacción al xlsx (Hoja Transacciones) y re-sincroniza
    la DB. Hace backup automático antes.

    Valores válidos:
    - tipo: Ingreso, Gasto, Pago, Ajuste, Inversión, Retiro inversión, Venta inversión
    - tipo_flujo: Ingreso, Ingreso fijo, Ingreso variable, Ingreso no operativo,
      Ingreso real, Gasto, Deuda, Inversión, Ajuste
    - categoria: ver `profile().catalogos_canon.categorias_todas_canon`
    - metodo_pago: ver `profile().catalogos_canon.metodos_pago`
    - deuda_asociada / cajita_asociada: opcional, ver catálogos respectivos
    """
    fecha_dt = datetime.fromisoformat(fecha)
    backup = _backup_xlsx(f"add_tx_{descripcion[:20]}")
    result = _append_to_xlsx([
        (fecha_dt, descripcion, categoria, tipo, monto, metodo_pago, notas,
         tipo_flujo, deuda_asociada, cajita_asociada)
    ])
    sync_stats = sync_mod.run_sync(XLSX_PATH, DB_PATH)
    return {
        "added": {
            "fecha": fecha, "descripcion": descripcion, "categoria": categoria,
            "tipo": tipo, "monto": monto, "metodo_pago": metodo_pago,
            "notas": notas, "tipo_flujo": tipo_flujo,
            "deuda_asociada": deuda_asociada, "cajita_asociada": cajita_asociada,
        },
        "xlsx_row": result["xlsx_rows"][0],
        "backup": str(backup),
        "synced": True,
        "new_total_transacciones": sync_stats["transacciones"],
    }


@mcp.tool()
def add_transactions_batch(transacciones: list[dict]) -> dict:
    """
    Agrega varias transacciones de una vez (un solo backup, una sola
    sync). Cada elemento debe tener las mismas keys que `add_transaction`.

    Útil cuando importas movimientos de un statement o varias capturas a
    la vez.
    """
    rows = []
    summary_added = []
    for tx in transacciones:
        fecha_dt = datetime.fromisoformat(tx["fecha"])
        rows.append((
            fecha_dt, tx["descripcion"], tx["categoria"], tx["tipo"],
            float(tx["monto"]), tx["metodo_pago"], tx.get("notas", ""),
            tx.get("tipo_flujo", "Gasto"),
            tx.get("deuda_asociada"), tx.get("cajita_asociada"),
        ))
        summary_added.append({k: tx.get(k) for k in ("fecha","descripcion","monto","metodo_pago","tipo")})

    backup = _backup_xlsx(f"batch_{len(rows)}")
    result = _append_to_xlsx(rows)
    sync_stats = sync_mod.run_sync(XLSX_PATH, DB_PATH)
    return {
        "added_count": len(rows),
        "xlsx_rows": result["xlsx_rows"],
        "backup": str(backup),
        "synced": True,
        "new_total_transacciones": sync_stats["transacciones"],
        "items": summary_added,
    }


@mcp.tool()
def update_transaction(
    xlsx_row: int,
    descripcion: Optional[str] = None,
    categoria: Optional[str] = None,
    tipo: Optional[str] = None,
    monto: Optional[float] = None,
    metodo_pago: Optional[str] = None,
    notas: Optional[str] = None,
    tipo_flujo: Optional[str] = None,
    deuda_asociada: Optional[str] = None,
    cajita_asociada: Optional[str] = None,
) -> dict:
    """
    Edita una transacción existente por fila del xlsx (obtén `xlsx_row`
    desde `transactions(...)`). Solo modifica los campos pasados. Hace
    backup automático antes.
    """
    from openpyxl import load_workbook as _load
    backup = _backup_xlsx(f"update_row_{xlsx_row}")
    wb = _load(XLSX_PATH)
    ws = wb["Transacciones"]
    before = [ws.cell(row=xlsx_row, column=c).value for c in range(1, 11)]
    field_to_col = {
        "descripcion": 2, "categoria": 3, "tipo": 4, "monto": 5,
        "metodo_pago": 6, "notas": 7, "tipo_flujo": 8,
        "deuda_asociada": 9, "cajita_asociada": 10,
    }
    changes = {}
    for k, v in (
        ("descripcion", descripcion), ("categoria", categoria), ("tipo", tipo),
        ("monto", monto), ("metodo_pago", metodo_pago), ("notas", notas),
        ("tipo_flujo", tipo_flujo), ("deuda_asociada", deuda_asociada),
        ("cajita_asociada", cajita_asociada),
    ):
        if v is not None:
            old = ws.cell(row=xlsx_row, column=field_to_col[k]).value
            ws.cell(row=xlsx_row, column=field_to_col[k]).value = v
            changes[k] = {"before": old, "after": v}
    wb.save(XLSX_PATH)
    sync_mod.run_sync(XLSX_PATH, DB_PATH)
    after = [ws.cell(row=xlsx_row, column=c).value for c in range(1, 11)]
    return {
        "xlsx_row": xlsx_row,
        "changes": changes,
        "row_before": before,
        "row_after": after,
        "backup": str(backup),
    }


# ===========================================================================
# Entry point
# ===========================================================================
if __name__ == "__main__":
    mcp.run()
