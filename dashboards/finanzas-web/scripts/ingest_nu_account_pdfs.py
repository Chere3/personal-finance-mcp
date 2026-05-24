import os
#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import unicodedata
from copy import copy
from datetime import date, datetime
from pathlib import Path
from openpyxl import load_workbook
import fitz

DEFAULT_XLSX = Path(os.environ.get('FINANZAS_XLSX', str(Path.home() / 'Library/CloudStorage/OneDrive-Personal/Documentos/Finanzas_Personales_2026.xlsx')))
DEFAULT_PDF_DIR = Path(os.environ.get('NU_PDF_DIR', str(Path.home() / '.hermes/document_cache')))
DEFAULT_STATE = Path(os.environ.get('NU_STATE_FILE', str(Path.home() / 'Library/CloudStorage/OneDrive-Personal/Documentos/finanzas-dashboard/data/nu_ingest_state.json')))

MONTHS = {'ene':1,'feb':2,'mar':3,'abr':4,'may':5,'jun':6,'jul':7,'ago':8,'sep':9,'oct':10,'nov':11,'dic':12}


def norm(s: str) -> str:
    s = s or ''
    s = ''.join(ch for ch in unicodedata.normalize('NFD', s) if unicodedata.category(ch) != 'Mn')
    s = s.lower().strip()
    s = re.sub(r'\s+', ' ', s)
    return s


def parse_date_line(s: str):
    m = re.match(r'^(\d{1,2})\s+([A-Za-zÁÉÍÓÚáéíóú]{3})\s+(\d{4})$', s.strip())
    if not m:
        return None
    d = int(m.group(1)); mon = MONTHS.get(norm(m.group(2))[:3]); y = int(m.group(3))
    if not mon:
        return None
    try:
        return date(y, mon, d)
    except Exception:
        return None


def parse_amount_line(s: str):
    m = re.match(r'^([+-])\$([\d,]+\.\d{2})$', s.replace(' ', '').strip())
    if not m:
        return None
    return m.group(1), float(m.group(2).replace(',', ''))


def event_id(dt: date, desc: str, sign: str, amt: float, source: str) -> str:
    raw = f'{dt.isoformat()}|{norm(desc)}|{sign}|{amt:.2f}|{source}'
    return hashlib.sha1(raw.encode('utf-8')).hexdigest()


def classify(desc: str, sign: str):
    d = norm(desc)
    if 'pago a tu tarjeta de credito' in d:
        return 'Pago de tarjeta de crédito', 'Deudas / Créditos', 'Pago', 'Tarjeta débito', 'Deuda'
    if 'deposito en cajita' in d:
        if sign == '-':
            return 'Depósito en Cajita Nu', 'Inversiones', 'Inversión', 'Tarjeta débito', 'Inversión'
        return 'Retiro de Cajita Nu', 'Inversiones', 'Retiro inversión', 'Tarjeta débito', 'Inversión'
    if 'limite convertido en saldo' in d:
        return 'Disposición de saldo Nu', 'Deudas / Créditos', 'Gasto', 'Tarjeta débito', 'Gasto'
    if 'iva de disposicion de saldo' in d:
        return 'IVA de disposición de saldo', 'Deudas / Créditos', 'Pago', 'Tarjeta débito', 'Deuda'
    if 'intereses de disposicion de saldo' in d:
        return 'Intereses de disposición de saldo', 'Deudas / Créditos', 'Pago', 'Tarjeta débito', 'Deuda'

    if sign == '+':
        return desc, 'Otros ingresos', 'Ingreso', 'Transferencia', 'Ingreso no operativo'
    return desc, 'Gastos imprevistos', 'Gasto', 'Tarjeta débito', 'Gasto'


def extract_movements(pdf: Path):
    text = '\n'.join(pg.get_text('text') for pg in fitz.open(pdf))
    if 'movimientos en tu cuenta' not in text.lower():
        return []

    i = text.lower().find('movimientos en tu cuenta')
    tail = text[i:]
    stops = ['Detalle de movimientos de tus cajitas', 'DINERO GENERADO EN TU CUENTA NU', 'Con estos movimientos']
    end = len(tail)
    for s in stops:
        j = tail.lower().find(s.lower())
        if j != -1:
            end = min(end, j)
    sec = tail[:end]

    lines = [ln.strip() for ln in sec.splitlines() if ln.strip()]
    out = []
    idx = 0
    while idx < len(lines):
        dt = parse_date_line(lines[idx])
        if not dt:
            idx += 1
            continue

        j = idx + 1
        while j < len(lines) and (lines[j].startswith('DEL ') or lines[j] == 'FECHA' or 'MONTO EN PESOS' in lines[j]):
            j += 1
        if j >= len(lines):
            break

        desc = lines[j]
        k = j + 1
        amt = None
        while k < len(lines):
            pa = parse_amount_line(lines[k])
            if pa:
                amt = pa
                break
            if parse_date_line(lines[k]):
                break
            k += 1

        if amt:
            sign, amount = amt
            out.append((dt, desc, sign, amount))
            idx = k + 1
        else:
            idx = j + 1

    return out


def load_state(state_path: Path):
    if not state_path.exists():
        return {'processed_event_ids': [], 'last_run_at': None}
    return json.loads(state_path.read_text(encoding='utf-8'))


def save_state(state_path: Path, state: dict):
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding='utf-8')


def main():
    ap = argparse.ArgumentParser(description='Idempotent Nu account PDF ingestion')
    ap.add_argument('--xlsx', default=str(DEFAULT_XLSX))
    ap.add_argument('--pdf-dir', default=str(DEFAULT_PDF_DIR))
    ap.add_argument('--state', default=str(DEFAULT_STATE))
    ap.add_argument('--dry-run', action='store_true')
    args = ap.parse_args()

    xlsx = Path(args.xlsx).expanduser()
    pdf_dir = Path(args.pdf_dir).expanduser()
    state_path = Path(args.state).expanduser()

    state = load_state(state_path)
    processed = set(state.get('processed_event_ids', []))

    pdfs = sorted(pdf_dir.glob('*.pdf'))
    extracted = []
    for p in pdfs:
        for dt, desc, sign, amount in extract_movements(p):
            eid = event_id(dt, desc, sign, amount, p.name)
            extracted.append({'eid': eid, 'date': dt, 'desc': desc, 'sign': sign, 'amount': amount, 'source': p.name})

    # source dedupe by business key (ignore source copy)
    business = {}
    for x in extracted:
        k = (x['date'], norm(x['desc']), x['sign'], round(x['amount'], 2))
        business[k] = x
    extracted = sorted(business.values(), key=lambda x: (x['date'], x['amount'], x['desc']))

    wb = load_workbook(xlsx)
    ws = wb['Transacciones']

    existing_keys = set()
    last = 2
    for r in range(3, ws.max_row + 1):
        vals = [ws.cell(r, c).value for c in range(1, 9)]
        if any(v not in (None, '') for v in vals):
            last = r
        f, desc, cat, typ, amt, method = vals[0], vals[1], vals[2], vals[3], vals[4], vals[5]
        if not (f and desc and typ and amt not in (None, '')):
            continue
        if hasattr(f, 'date'):
            f = f.date()
        existing_keys.add((f, norm(str(desc)), str(typ).strip(), round(float(amt), 2), str(method or '').strip()))

    inserts = []
    for x in extracted:
        if x['eid'] in processed:
            continue
        dsc, cat, typ, method, flow = classify(x['desc'], x['sign'])
        wk = (x['date'], norm(dsc), typ, round(float(x['amount']), 2), method)
        if wk in existing_keys:
            processed.add(x['eid'])
            continue
        note = f'Importado automático (PDF Cuenta Nu: {x["source"]}) | Original: {x["desc"]}'
        inserts.append([
            datetime(x['date'].year, x['date'].month, x['date'].day),
            dsc, cat, typ, float(x['amount']), method, note, flow,
            x['eid'],
        ])
        existing_keys.add(wk)
        processed.add(x['eid'])

    print(f'pdfs_scanned={len(pdfs)} extracted={len(extracted)} to_insert={len(inserts)}')

    if args.dry_run:
        return

    ts = datetime.now().strftime('%Y%m%d-%H%M%S')
    backup = xlsx.with_name(f'{xlsx.stem}.backup_pre_nu_ingest_{ts}{xlsx.suffix}')
    shutil.copy2(xlsx, backup)

    odd_template = last if last % 2 == 1 else max(3, last - 1)
    even_template = last if last % 2 == 0 else max(4, last - 1)

    start = last + 1
    for i, row in enumerate(inserts):
        r = start + i
        tpl = odd_template if r % 2 == 1 else even_template
        for c, v in enumerate(row[:8], start=1):
            cell = ws.cell(r, c, value=v)
            tcell = ws.cell(tpl, c)
            cell._style = copy(tcell._style)
            cell.number_format = tcell.number_format
        ws.cell(r, 1).number_format = 'DD/MM/YYYY'
        ws.cell(r, 5).number_format = '"$"#,##0.00'

    new_last = start + len(inserts) - 1 if inserts else last
    ref = f'A2:H{new_last}'
    ws.auto_filter.ref = ref
    for t in ws.tables.values():
        t.ref = ref
        if t.autoFilter is not None:
            t.autoFilter.ref = ref

    wb.save(xlsx)

    state['processed_event_ids'] = sorted(processed)
    state['last_run_at'] = datetime.now().isoformat(timespec='seconds')
    save_state(state_path, state)

    print(f'backup={backup}')
    print(f'new_last_row={new_last}')


if __name__ == '__main__':
    main()
