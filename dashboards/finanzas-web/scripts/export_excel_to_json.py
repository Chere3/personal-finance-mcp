from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, date
from pathlib import Path
from openpyxl import load_workbook
from finance_integrity_audit import run_audit

ROOT = Path(__file__).resolve().parents[1]
_DEFAULT_XLSX = Path.home() / 'Library/CloudStorage/OneDrive-Personal/Documentos/Finanzas_Personales_2026.xlsx'


def resolve_xlsx_path(cli_arg: str | None = None) -> Path:
    """Resolve xlsx path: CLI flag > FINANZAS_XLSX env > config.json > default."""
    if cli_arg:
        return Path(cli_arg).expanduser()
    env = os.environ.get('FINANZAS_XLSX')
    if env:
        return Path(env).expanduser()
    cfg_file = ROOT / 'config.json'
    if cfg_file.exists():
        try:
            cfg = json.loads(cfg_file.read_text(encoding='utf-8'))
            if cfg.get('xlsx_path'):
                return Path(cfg['xlsx_path']).expanduser()
        except Exception:
            pass
    return _DEFAULT_XLSX


def to_iso(value):
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if value is None:
        return None
    return str(value)


def norm_str(value):
    if value is None:
        return ''
    return str(value).strip()


def parse_rows(xlsx_path: Path):
    wb = load_workbook(xlsx_path, data_only=True)
    ws = wb['Transacciones']

    # Header is row 2 in this workbook
    # Cols A..J: Fecha, Descripción, Categoría, Tipo, Monto, Método de pago, Notas, Tipo de flujo,
    #            Deuda asociada, Cajita asociada
    headers = [norm_str(ws.cell(2, c).value) for c in range(1, 11)]

    records = []
    for r in range(3, ws.max_row + 1):
        row_vals = [ws.cell(r, c).value for c in range(1, 11)]
        if all(v in (None, '') for v in row_vals):
            continue

        fecha = to_iso(row_vals[0])
        descripcion = norm_str(row_vals[1])
        categoria = norm_str(row_vals[2])
        tipo = norm_str(row_vals[3])
        monto = row_vals[4]
        metodo = norm_str(row_vals[5])
        notas = norm_str(row_vals[6])
        flujo = norm_str(row_vals[7])
        deuda_asociada = norm_str(row_vals[8])
        cajita_asociada = norm_str(row_vals[9])

        if not fecha or not descripcion or not tipo or monto in (None, ''):
            # Skip malformed/incomplete records from manually edited rows
            continue

        try:
            monto_f = float(monto)
        except (TypeError, ValueError):
            continue

        records.append(
            {
                'fecha': fecha,
                'descripcion': descripcion,
                'categoria': categoria,
                'tipo': tipo,
                'monto': round(monto_f, 2),
                'metodo_pago': metodo,
                'notas': notas,
                'tipo_flujo': flujo,
                'deuda_asociada': deuda_asociada,
                'cajita_asociada': cajita_asociada,
            }
        )

    debts_ws = wb['Deudas']
    debts = []
    for r in range(3, debts_ws.max_row + 1):
        deuda = norm_str(debts_ws.cell(r, 1).value)
        institucion = norm_str(debts_ws.cell(r, 2).value)

        if not deuda:
            continue
        if deuda.upper().startswith('TOTAL'):
            continue

        saldo_inicial = debts_ws.cell(r, 3).value
        saldo_actual = debts_ws.cell(r, 4).value
        tasa = debts_ws.cell(r, 5).value
        pago_min = debts_ws.cell(r, 6).value
        fecha_fin_raw = debts_ws.cell(r, 7).value
        fecha_fin = to_iso(fecha_fin_raw) if isinstance(fecha_fin_raw, (datetime, date)) else None
        notas_deuda = norm_str(debts_ws.cell(r, 8).value)

        try:
            saldo_inicial = float(saldo_inicial) if saldo_inicial not in (None, '') else 0.0
        except (TypeError, ValueError):
            saldo_inicial = 0.0

        try:
            saldo_actual = float(saldo_actual) if saldo_actual not in (None, '') else None
        except (TypeError, ValueError):
            saldo_actual = None

        try:
            tasa = float(tasa) if tasa not in (None, '') else None
        except (TypeError, ValueError):
            tasa = None

        try:
            pago_min = float(pago_min) if pago_min not in (None, '') else None
        except (TypeError, ValueError):
            pago_min = None

        saldo_visible = saldo_actual if saldo_actual is not None else saldo_inicial
        if saldo_visible <= 0:
            continue

        debts.append(
            {
                'deuda': deuda,
                'institucion': institucion,
                'saldo_inicial': round(saldo_inicial, 2),
                'saldo_actual': round(saldo_visible, 2),
                'tasa_anual': round(tasa, 6) if isinstance(tasa, float) else None,
                'pago_minimo': round(pago_min, 2) if isinstance(pago_min, float) else None,
                'fecha_fin_estimada': fecha_fin,
                'notas': notas_deuda,
            }
        )

    # === Agregados nuevos: pagos por deuda y saldos por cajita ===
    payments_by_debt = {}
    for rec in records:
        if rec.get('deuda_asociada'):
            d = rec['deuda_asociada']
            entry = payments_by_debt.setdefault(d, {'total_pagado': 0.0, 'count': 0, 'ultimo_pago': None})
            entry['total_pagado'] += rec['monto']
            entry['count'] += 1
            if entry['ultimo_pago'] is None or rec['fecha'] > entry['ultimo_pago']:
                entry['ultimo_pago'] = rec['fecha']
    payments_by_debt = {
        d: {'total_pagado': round(v['total_pagado'], 2), 'count': v['count'], 'ultimo_pago': v['ultimo_pago']}
        for d, v in payments_by_debt.items()
    }

    cajitas = {}
    for rec in records:
        if not rec.get('cajita_asociada'):
            continue
        cj = rec['cajita_asociada']
        entry = cajitas.setdefault(cj, {'depositos': 0.0, 'retiros': 0.0, 'count': 0})
        entry['count'] += 1
        if rec['tipo'] == 'Inversión':
            entry['depositos'] += rec['monto']
        elif rec['tipo'] == 'Retiro inversión':
            entry['retiros'] += rec['monto']
    cajitas = {
        c: {
            'depositos': round(v['depositos'], 2),
            'retiros': round(v['retiros'], 2),
            'saldo': round(v['depositos'] - v['retiros'], 2),
            'count': v['count'],
        }
        for c, v in cajitas.items()
    }

    return headers, records, debts, payments_by_debt, cajitas


def main():
    ap = argparse.ArgumentParser(description='Exporta Excel de finanzas → JSON')
    ap.add_argument('--xlsx', help='Ruta al .xlsx (sobreescribe env/config/default)')
    args = ap.parse_args()

    xlsx = resolve_xlsx_path(args.xlsx)
    if not xlsx.exists():
        print(f'ERROR: Excel no encontrado: {xlsx}', file=sys.stderr)
        sys.exit(1)

    out_path = ROOT / 'data' / 'transacciones.json'
    integrity_out = ROOT / 'data' / 'integrity_report.json'

    headers, records, debts, payments_by_debt, cajitas = parse_rows(xlsx)
    integrity_report = run_audit(xlsx)
    total_ahorro = round(sum(c['saldo'] for c in cajitas.values()), 2)
    payload = {
        'source_file': str(xlsx),
        'generated_at': datetime.now().isoformat(timespec='seconds'),
        'sheet': 'Transacciones',
        'headers': headers,
        'count': len(records),
        'records': records,
        'debt_sheet': 'Deudas',
        'debt_count': len(debts),
        'debt_total': round(sum(d['saldo_actual'] for d in debts), 2),
        'debts': debts,
        'payments_by_debt': payments_by_debt,
        'cajitas': cajitas,
        'total_ahorro_real': total_ahorro,
        'integrity_counts': integrity_report.get('counts', {}),
    }

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
    integrity_out.write_text(json.dumps(integrity_report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f'xlsx_path: {xlsx}')
    print(f'Exported {len(records)} records + {len(debts)} debts -> {out_path}')
    print(f'Wrote integrity report -> {integrity_out}')


if __name__ == '__main__':
    main()
