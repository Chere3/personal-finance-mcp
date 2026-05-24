"""
Sync xlsx OneDrive → SQLite local.

Normaliza las 11 hojas del Finanzas_Personales_2026.xlsx en tablas relacionales
para consultas rápidas. La hoja Transacciones es la source of truth para
agregados; las hojas pivote (Dashboard, Resumen Anual, Cierre Mensual, KPIs)
se snapshot tal-cual para referencia.

Uso:
    python sync_excel_to_db.py
    python sync_excel_to_db.py --xlsx /ruta/a/otro.xlsx
    python sync_excel_to_db.py --check   # solo reporta staleness
"""
from __future__ import annotations

import argparse
import hashlib
import os
import sqlite3
import sys
import warnings
from datetime import date, datetime
from pathlib import Path

warnings.filterwarnings("ignore")

from openpyxl import load_workbook

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_XLSX = Path(os.environ.get(
    "FINANZAS_XLSX",
    str(Path.home() / "Library/CloudStorage/OneDrive-Personal/Documentos/Finanzas_Personales_2026.xlsx"),
))
DEFAULT_DB = PROJECT_ROOT / "data" / "finanzas.db"


def md5_file(path: Path) -> str:
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()


def _to_date_str(v):
    if isinstance(v, (datetime, date)):
        return v.strftime("%Y-%m-%d")
    return v


def _to_float(v):
    if v is None or v == "":
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _to_str(v):
    if v is None:
        return None
    return str(v)


def create_schema(conn: sqlite3.Connection):
    cur = conn.cursor()
    cur.executescript(
        """
        DROP TABLE IF EXISTS transacciones;
        CREATE TABLE transacciones (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            fecha TEXT NOT NULL,                -- ISO YYYY-MM-DD
            descripcion TEXT,
            categoria TEXT,
            tipo TEXT,
            monto REAL,
            metodo_pago TEXT,
            notas TEXT,
            tipo_flujo TEXT,
            deuda_asociada TEXT,
            cajita_asociada TEXT,
            year INTEGER,
            month INTEGER,
            ymd TEXT,
            xlsx_row INTEGER
        );
        CREATE INDEX idx_tx_fecha ON transacciones(fecha);
        CREATE INDEX idx_tx_ym ON transacciones(year, month);
        CREATE INDEX idx_tx_tipo ON transacciones(tipo);
        CREATE INDEX idx_tx_cat ON transacciones(categoria);
        CREATE INDEX idx_tx_metodo ON transacciones(metodo_pago);
        CREATE INDEX idx_tx_flujo ON transacciones(tipo_flujo);

        DROP TABLE IF EXISTS deudas;
        CREATE TABLE deudas (
            nombre TEXT PRIMARY KEY,
            institucion TEXT,
            saldo_inicial REAL,
            saldo_actual REAL,
            tasa_anual REAL,
            pago_minimo REAL,
            fecha_fin_estimada TEXT,
            notas TEXT
        );

        DROP TABLE IF EXISTS metas_ahorro;
        CREATE TABLE metas_ahorro (
            nombre TEXT PRIMARY KEY,
            prioridad TEXT,
            monto_objetivo REAL,
            ahorrado_hasta_hoy REAL,
            pct_avance REAL,
            fecha_limite TEXT,
            notas TEXT,
            cajita_vinculada TEXT,
            saldo_cajita_actual REAL
        );

        DROP TABLE IF EXISTS tracker_ahorro_mensual;
        CREATE TABLE tracker_ahorro_mensual (
            mes TEXT PRIMARY KEY,
            meta REAL,
            real REAL,
            diferencia REAL,
            acum_ahorrado REAL,
            pct_vs_meta REAL,
            estado TEXT
        );

        DROP TABLE IF EXISTS saldo_cajitas;
        CREATE TABLE saldo_cajitas (
            cajita TEXT PRIMARY KEY,
            depositos REAL,
            retiros REAL,
            saldo REAL
        );

        DROP TABLE IF EXISTS cierre_mensual;
        CREATE TABLE cierre_mensual (
            mes TEXT PRIMARY KEY,
            ingreso_real REAL,
            gasto_operativo REAL,
            servicio_deuda REAL,
            inversion REAL,
            transferencias_internas REAL,
            ingreso_no_operativo REAL,
            ajustes REAL,
            resultado_operativo REAL,
            flujo_neto_externo REAL
        );

        DROP TABLE IF EXISTS kpis_quincenales;
        CREATE TABLE kpis_quincenales (
            periodo TEXT PRIMARY KEY,
            fecha_inicio TEXT,
            fecha_fin TEXT,
            ingreso_real REAL,
            gasto_operativo REAL,
            balance_operativo REAL,
            saving_rate_pct REAL,
            carga_deuda_pct REAL,
            flujo_deuda REAL,
            aporte_inversion REAL,
            salida_inversion REAL,
            inversion_neta REAL,
            ahorro_real REAL,
            saving_rate_real_pct REAL
        );

        DROP TABLE IF EXISTS resumen_anual;
        CREATE TABLE resumen_anual (
            mes TEXT PRIMARY KEY,
            ingresos REAL,
            gastos REAL,
            ahorro_neto REAL,
            pct_ahorro REAL,
            nota TEXT
        );

        DROP TABLE IF EXISTS ingresos_pivot;
        CREATE TABLE ingresos_pivot (
            fuente TEXT,
            categoria TEXT,
            mes TEXT,
            monto REAL,
            PRIMARY KEY (fuente, mes)
        );

        DROP TABLE IF EXISTS gastos_pivot;
        CREATE TABLE gastos_pivot (
            fuente TEXT,
            categoria TEXT,
            mes TEXT,
            monto REAL,
            PRIMARY KEY (fuente, mes)
        );

        DROP TABLE IF EXISTS catalogo;
        CREATE TABLE catalogo (
            tipo TEXT NOT NULL,
            valor TEXT NOT NULL,
            orden INTEGER,
            PRIMARY KEY (tipo, valor)
        );

        DROP TABLE IF EXISTS meta_sync;
        CREATE TABLE meta_sync (
            key TEXT PRIMARY KEY,
            value TEXT
        );
        """
    )
    conn.commit()


def sync_transacciones(wb, conn):
    ws = wb["Transacciones"]
    cur = conn.cursor()
    inserted = 0
    for xlsx_row, row in enumerate(ws.iter_rows(values_only=False), start=1):
        if xlsx_row <= 2:
            continue
        vals = [c.value for c in row]
        fecha = vals[0] if len(vals) > 0 else None
        if not isinstance(fecha, (datetime, date)):
            continue
        fecha_str = fecha.strftime("%Y-%m-%d")
        ymd = fecha_str
        year, month = fecha.year, fecha.month
        cur.execute(
            """INSERT INTO transacciones
            (fecha, descripcion, categoria, tipo, monto, metodo_pago, notas,
             tipo_flujo, deuda_asociada, cajita_asociada, year, month, ymd, xlsx_row)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                fecha_str,
                _to_str(vals[1] if len(vals) > 1 else None),
                _to_str(vals[2] if len(vals) > 2 else None),
                _to_str(vals[3] if len(vals) > 3 else None),
                _to_float(vals[4] if len(vals) > 4 else None),
                _to_str(vals[5] if len(vals) > 5 else None),
                _to_str(vals[6] if len(vals) > 6 else None),
                _to_str(vals[7] if len(vals) > 7 else None),
                _to_str(vals[8] if len(vals) > 8 else None),
                _to_str(vals[9] if len(vals) > 9 else None),
                year,
                month,
                ymd,
                xlsx_row,
            ),
        )
        inserted += 1
    conn.commit()
    return inserted


def sync_deudas(wb, conn):
    ws = wb["Deudas"]
    cur = conn.cursor()
    inserted = 0
    for i, row in enumerate(ws.iter_rows(values_only=True)):
        if i < 2:
            continue
        if not row or not row[0]:
            continue
        cur.execute(
            """INSERT OR REPLACE INTO deudas
            (nombre, institucion, saldo_inicial, saldo_actual, tasa_anual,
             pago_minimo, fecha_fin_estimada, notas)
            VALUES (?,?,?,?,?,?,?,?)""",
            (
                _to_str(row[0]),
                _to_str(row[1]),
                _to_float(row[2]),
                _to_float(row[3]),
                _to_float(row[4]),
                _to_float(row[5]),
                _to_date_str(row[6]) if isinstance(row[6], (datetime, date)) else _to_str(row[6]),
                _to_str(row[7]) if len(row) > 7 else None,
            ),
        )
        inserted += 1
    conn.commit()
    return inserted


def sync_metas(wb, conn):
    """Hoja Metas tiene 3 secciones: metas, tracker mensual, saldo cajitas."""
    ws = wb["Metas"]
    rows = list(ws.iter_rows(values_only=True))
    cur = conn.cursor()
    metas_n = tracker_n = cajitas_n = 0

    # Detectar secciones por encabezados
    sections = []  # (start_idx, header_text)
    for i, r in enumerate(rows):
        if r and r[0]:
            s = str(r[0]).upper()
            if "METAS DE AHORRO" in s:
                sections.append((i, "metas"))
            elif "TRACKER MENSUAL" in s:
                sections.append((i, "tracker"))
            elif "SALDO POR CAJITA" in s or "SALDO POR CAJITA" in s.upper():
                sections.append((i, "cajitas"))

    def section_range(name):
        starts = [s[0] for s in sections if s[1] == name]
        if not starts:
            return None, None
        start = starts[0]
        # End = next section start, or end of sheet
        ends = [s[0] for s in sections if s[0] > start]
        end = ends[0] if ends else len(rows)
        return start, end

    # METAS
    s, e = section_range("metas")
    if s is not None:
        # Header en s+1, datos desde s+2
        for r in rows[s + 2 : e]:
            if not r or not r[0]:
                continue
            cur.execute(
                """INSERT OR REPLACE INTO metas_ahorro
                (nombre, prioridad, monto_objetivo, ahorrado_hasta_hoy, pct_avance,
                 fecha_limite, notas, cajita_vinculada, saldo_cajita_actual)
                VALUES (?,?,?,?,?,?,?,?,?)""",
                (
                    _to_str(r[0]),
                    _to_str(r[1]) if len(r) > 1 else None,
                    _to_float(r[2]) if len(r) > 2 else None,
                    _to_float(r[3]) if len(r) > 3 else None,
                    _to_float(r[4]) if len(r) > 4 else None,
                    _to_date_str(r[5]) if len(r) > 5 and isinstance(r[5], (datetime, date)) else (_to_str(r[5]) if len(r) > 5 else None),
                    _to_str(r[6]) if len(r) > 6 else None,
                    _to_str(r[7]) if len(r) > 7 else None,
                    _to_float(r[8]) if len(r) > 8 else None,
                ),
            )
            metas_n += 1

    # TRACKER MENSUAL
    s, e = section_range("tracker")
    if s is not None:
        for r in rows[s + 2 : e]:
            if not r or not r[0]:
                continue
            cur.execute(
                """INSERT OR REPLACE INTO tracker_ahorro_mensual
                (mes, meta, real, diferencia, acum_ahorrado, pct_vs_meta, estado)
                VALUES (?,?,?,?,?,?,?)""",
                (
                    _to_str(r[0]),
                    _to_float(r[1]) if len(r) > 1 else None,
                    _to_float(r[2]) if len(r) > 2 else None,
                    _to_float(r[3]) if len(r) > 3 else None,
                    _to_float(r[4]) if len(r) > 4 else None,
                    _to_float(r[5]) if len(r) > 5 else None,
                    _to_str(r[6]) if len(r) > 6 else None,
                ),
            )
            tracker_n += 1

    # SALDO POR CAJITA
    s, e = section_range("cajitas")
    if s is not None:
        for r in rows[s + 2 : e]:
            if not r or not r[0]:
                continue
            cur.execute(
                """INSERT OR REPLACE INTO saldo_cajitas
                (cajita, depositos, retiros, saldo) VALUES (?,?,?,?)""",
                (
                    _to_str(r[0]),
                    _to_float(r[1]) if len(r) > 1 else None,
                    _to_float(r[2]) if len(r) > 2 else None,
                    _to_float(r[3]) if len(r) > 3 else None,
                ),
            )
            cajitas_n += 1

    conn.commit()
    return metas_n, tracker_n, cajitas_n


def sync_cierre_mensual(wb, conn):
    ws = wb["Cierre Mensual"]
    cur = conn.cursor()
    rows = list(ws.iter_rows(values_only=True))
    n = 0
    # Header en row 2 (idx 2), datos desde idx 3
    for r in rows[3:]:
        if not r or not r[0]:
            continue
        cur.execute(
            """INSERT OR REPLACE INTO cierre_mensual
            (mes, ingreso_real, gasto_operativo, servicio_deuda, inversion,
             transferencias_internas, ingreso_no_operativo, ajustes,
             resultado_operativo, flujo_neto_externo)
            VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (
                _to_str(r[0]),
                _to_float(r[1]) if len(r) > 1 else None,
                _to_float(r[2]) if len(r) > 2 else None,
                _to_float(r[3]) if len(r) > 3 else None,
                _to_float(r[4]) if len(r) > 4 else None,
                _to_float(r[5]) if len(r) > 5 else None,
                _to_float(r[6]) if len(r) > 6 else None,
                _to_float(r[7]) if len(r) > 7 else None,
                _to_float(r[8]) if len(r) > 8 else None,
                _to_float(r[9]) if len(r) > 9 else None,
            ),
        )
        n += 1
    conn.commit()
    return n


def sync_kpis_quincenales(wb, conn):
    ws = wb["KPIs Quincenales"]
    cur = conn.cursor()
    rows = list(ws.iter_rows(values_only=True))
    n = 0
    for r in rows[3:]:
        if not r or not r[0]:
            continue
        cur.execute(
            """INSERT OR REPLACE INTO kpis_quincenales
            (periodo, fecha_inicio, fecha_fin, ingreso_real, gasto_operativo,
             balance_operativo, saving_rate_pct, carga_deuda_pct, flujo_deuda,
             aporte_inversion, salida_inversion, inversion_neta, ahorro_real,
             saving_rate_real_pct)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                _to_str(r[0]),
                _to_date_str(r[1]) if len(r) > 1 and isinstance(r[1], (datetime, date)) else _to_str(r[1] if len(r) > 1 else None),
                _to_date_str(r[2]) if len(r) > 2 and isinstance(r[2], (datetime, date)) else _to_str(r[2] if len(r) > 2 else None),
                _to_float(r[3]) if len(r) > 3 else None,
                _to_float(r[4]) if len(r) > 4 else None,
                _to_float(r[5]) if len(r) > 5 else None,
                _to_float(r[6]) if len(r) > 6 else None,
                _to_float(r[7]) if len(r) > 7 else None,
                _to_float(r[8]) if len(r) > 8 else None,
                _to_float(r[9]) if len(r) > 9 else None,
                _to_float(r[10]) if len(r) > 10 else None,
                _to_float(r[11]) if len(r) > 11 else None,
                _to_float(r[12]) if len(r) > 12 else None,
                _to_float(r[13]) if len(r) > 13 else None,
            ),
        )
        n += 1
    conn.commit()
    return n


def sync_resumen_anual(wb, conn):
    ws = wb["Resumen Anual"]
    cur = conn.cursor()
    rows = list(ws.iter_rows(values_only=True))
    n = 0
    # Header en idx 1, datos desde idx 2
    for r in rows[2:]:
        if not r or not r[0]:
            continue
        cur.execute(
            """INSERT OR REPLACE INTO resumen_anual
            (mes, ingresos, gastos, ahorro_neto, pct_ahorro, nota)
            VALUES (?,?,?,?,?,?)""",
            (
                _to_str(r[0]),
                _to_float(r[1]) if len(r) > 1 else None,
                _to_float(r[2]) if len(r) > 2 else None,
                _to_float(r[3]) if len(r) > 3 else None,
                _to_float(r[4]) if len(r) > 4 else None,
                _to_str(r[5]) if len(r) > 5 else None,
            ),
        )
        n += 1
    conn.commit()
    return n


def sync_pivot(wb, conn, sheet_name, table_name):
    """Hojas Ingresos/Gastos: filas=fuente, cols=meses Jan..Dec."""
    ws = wb[sheet_name]
    cur = conn.cursor()
    rows = list(ws.iter_rows(values_only=True))
    if len(rows) < 2:
        return 0
    header = rows[1]
    # header: ('Fuente', 'Categoría', 'Jan', 'Feb', ..., 'Dec', 'TOTAL ANUAL')
    months = []
    for i, h in enumerate(header):
        if h in ("Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"):
            months.append((i, h))
    n = 0
    for r in rows[2:]:
        if not r or not r[0]:
            continue
        fuente = _to_str(r[0])
        categoria = _to_str(r[1]) if len(r) > 1 else None
        for col_idx, mes in months:
            val = _to_float(r[col_idx]) if len(r) > col_idx else None
            if val is None or val == 0:
                continue
            cur.execute(
                f"""INSERT OR REPLACE INTO {table_name}
                (fuente, categoria, mes, monto) VALUES (?,?,?,?)""",
                (fuente, categoria, mes, val),
            )
            n += 1
    conn.commit()
    return n


def sync_catalogos(wb, conn):
    ws = wb["Catalogos"]
    rows = list(ws.iter_rows(values_only=True))
    if not rows:
        return 0
    header = rows[0]
    # Mapeo de columna -> tipo de catálogo (algunos col-indices son listas)
    col_to_tipo = {}
    for i, h in enumerate(header):
        if h in (
            "tipos","categorias_ingreso_canon","categorias_gasto_canon",
            "categorias_otros_canon","categorias_todas_canon",
            "metodos_pago","deudas_canon","cajitas_canon",
        ):
            col_to_tipo[i] = h
    cur = conn.cursor()
    n = 0
    for orden, r in enumerate(rows[1:], start=1):
        for col_idx, tipo in col_to_tipo.items():
            val = r[col_idx] if len(r) > col_idx else None
            if val:
                cur.execute(
                    "INSERT OR REPLACE INTO catalogo (tipo, valor, orden) VALUES (?,?,?)",
                    (tipo, str(val), orden),
                )
                n += 1
    conn.commit()
    return n


def write_meta(conn, xlsx_path: Path):
    mtime = datetime.fromtimestamp(xlsx_path.stat().st_mtime).isoformat()
    md5 = md5_file(xlsx_path)
    now = datetime.now().isoformat()
    cur = conn.cursor()
    for k, v in [
        ("xlsx_path", str(xlsx_path)),
        ("xlsx_mtime", mtime),
        ("xlsx_md5", md5),
        ("last_sync", now),
    ]:
        cur.execute(
            "INSERT OR REPLACE INTO meta_sync (key, value) VALUES (?,?)", (k, v)
        )
    conn.commit()


def check_staleness(db_path: Path, xlsx_path: Path) -> dict:
    if not db_path.exists():
        return {"stale": True, "reason": "db_missing"}
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    cur.execute("SELECT key, value FROM meta_sync")
    meta = dict(cur.fetchall())
    conn.close()
    if not xlsx_path.exists():
        return {"stale": True, "reason": "xlsx_missing", "meta": meta}
    current_md5 = md5_file(xlsx_path)
    if meta.get("xlsx_md5") != current_md5:
        return {
            "stale": True,
            "reason": "xlsx_changed",
            "db_md5": meta.get("xlsx_md5"),
            "xlsx_md5": current_md5,
            "last_sync": meta.get("last_sync"),
        }
    return {"stale": False, "last_sync": meta.get("last_sync"), "xlsx_md5": current_md5}


def run_sync(xlsx_path: Path, db_path: Path) -> dict:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    # Copia local del xlsx para evitar problemas con OneDrive durante read
    tmp_xlsx = Path("/tmp") / f"finanzas_sync_{os.getpid()}.xlsx"
    import shutil
    shutil.copy(xlsx_path, tmp_xlsx)
    wb = load_workbook(tmp_xlsx, data_only=True, read_only=True)
    conn = sqlite3.connect(db_path)
    try:
        create_schema(conn)
        stats = {}
        stats["transacciones"] = sync_transacciones(wb, conn)
        stats["deudas"] = sync_deudas(wb, conn)
        m, t, c = sync_metas(wb, conn)
        stats["metas_ahorro"] = m
        stats["tracker_ahorro_mensual"] = t
        stats["saldo_cajitas"] = c
        stats["cierre_mensual"] = sync_cierre_mensual(wb, conn)
        stats["kpis_quincenales"] = sync_kpis_quincenales(wb, conn)
        stats["resumen_anual"] = sync_resumen_anual(wb, conn)
        stats["ingresos_pivot"] = sync_pivot(wb, conn, "Ingresos", "ingresos_pivot")
        stats["gastos_pivot"] = sync_pivot(wb, conn, "Gastos", "gastos_pivot")
        stats["catalogo"] = sync_catalogos(wb, conn)
        write_meta(conn, xlsx_path)
        return stats
    finally:
        conn.close()
        tmp_xlsx.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--xlsx", default=str(DEFAULT_XLSX))
    parser.add_argument("--db", default=str(DEFAULT_DB))
    parser.add_argument("--check", action="store_true", help="solo reporta staleness")
    args = parser.parse_args()

    xlsx = Path(args.xlsx)
    db = Path(args.db)

    if args.check:
        status = check_staleness(db, xlsx)
        print(status)
        sys.exit(0 if not status.get("stale") else 2)

    if not xlsx.exists():
        print(f"ERROR: xlsx no encontrado: {xlsx}", file=sys.stderr)
        sys.exit(1)

    print(f"Sincronizando: {xlsx} → {db}")
    stats = run_sync(xlsx, db)
    print("\nResumen de sync:")
    for tbl, n in stats.items():
        print(f"  {tbl:<28} {n:>6} filas")
    print(f"\nDB: {db}  ({db.stat().st_size/1024:.1f} KB)")


if __name__ == "__main__":
    main()
