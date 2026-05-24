import os
#!/usr/bin/env python3
from __future__ import annotations

import argparse
import re
import shutil
from collections import defaultdict
from copy import copy
from datetime import datetime
from pathlib import Path
from openpyxl import load_workbook

DEFAULT_XLSX = Path(os.environ.get('FINANZAS_XLSX', str(Path.home() / 'Library/CloudStorage/OneDrive-Personal/Documentos/Finanzas_Personales_2026.xlsx')))


def norm_desc(s: str) -> str:
    s = (s or '').strip().lower()
    s = re.sub(r'\s+', ' ', s)
    return s


def keep_score(row: dict) -> float:
    note = row['note'].lower()
    s = 0.0
    if 'importado desde estado de cuenta' in note:
        s += 30
    if 'conciliación estado ualá' in note:
        s += 25
    if 'manual' in note:
        s += 20
    if 'pdf cuenta nu' in note:
        s -= 10
    if row['method'] in ('Tarjeta Nu', 'Tarjeta Ualá', 'Tarjeta Vexi', 'GBM', 'Transferencia'):
        s += 5
    s += max(0, 10000 - row['row']) / 10000.0
    return s


def build_key(row: dict, mode: str):
    if mode == 'strict':
        return (row['date'], row['desc_norm'], row['type'], row['amount'], row['method'])
    if mode == 'strict_cfo':
        return (row['date'], row['desc_norm'], row['type'], row['amount'])
    raise ValueError(f'Unsupported mode: {mode}')


def main():
    ap = argparse.ArgumentParser(description='Deduplicate Transacciones rows with backup safety')
    ap.add_argument('--xlsx', default=str(DEFAULT_XLSX))
    ap.add_argument('--mode', choices=['strict', 'strict_cfo'], default='strict_cfo')
    ap.add_argument('--dry-run', action='store_true')
    args = ap.parse_args()

    xlsx = Path(args.xlsx).expanduser()
    wb = load_workbook(xlsx)
    ws = wb['Transacciones']

    rows = []
    for r in range(3, ws.max_row + 1):
        vals = [ws.cell(r, c).value for c in range(1, 9)]
        if all(v in (None, '') for v in vals):
            continue
        f, desc, cat, typ, amt, method, note, flow = vals
        if not (f and desc and typ and amt not in (None, '')):
            continue
        if hasattr(f, 'date'):
            f = f.date()
        rows.append({
            'row': r,
            'date': f,
            'desc': str(desc),
            'desc_norm': norm_desc(str(desc)),
            'type': str(typ).strip(),
            'amount': round(float(amt), 2),
            'method': str(method or '').strip(),
            'note': str(note or ''),
        })

    groups = defaultdict(list)
    for row in rows:
        groups[build_key(row, args.mode)].append(row)

    to_delete = []
    groups_count = 0
    for _, items in groups.items():
        if len(items) <= 1:
            continue
        groups_count += 1
        best = sorted(items, key=lambda x: (-keep_score(x), x['row']))[0]
        for it in items:
            if it['row'] != best['row']:
                to_delete.append(it['row'])

    to_delete = sorted(set(to_delete), reverse=True)

    print(f'duplicate_groups={groups_count}')
    print(f'rows_to_delete={len(to_delete)}')

    if args.dry_run:
        print('dry-run: no changes written')
        return

    ts = datetime.now().strftime('%Y%m%d-%H%M%S')
    backup = xlsx.with_name(f'{xlsx.stem}.backup_pre_dedupe_{args.mode}_{ts}{xlsx.suffix}')
    shutil.copy2(xlsx, backup)

    for r in to_delete:
        ws.delete_rows(r, 1)

    last = 2
    for r in range(3, ws.max_row + 1):
        vals = [ws.cell(r, c).value for c in range(1, 9)]
        if any(v not in (None, '') for v in vals):
            last = r

    ref = f'A2:H{last}'
    ws.auto_filter.ref = ref
    for t in ws.tables.values():
        t.ref = ref
        if t.autoFilter is not None:
            t.autoFilter.ref = ref

    wb.save(xlsx)

    print(f'backup={backup}')
    print(f'new_last_row={last}')


if __name__ == '__main__':
    main()
