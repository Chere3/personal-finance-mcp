import os
#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import re
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path
from openpyxl import load_workbook

DEFAULT_XLSX = Path(os.environ.get('FINANZAS_XLSX', str(Path.home() / 'Library/CloudStorage/OneDrive-Personal/Documentos/Finanzas_Personales_2026.xlsx')))
GASTOS_IMPREVISTOS_CONCENTRATION_THRESHOLD = 0.28
OPERATIONAL_EXPENSE_FLOW = 'Gasto'
DEBT_CATEGORY = 'Deudas / Créditos'
GASTOS_IMPREVISTOS_CATEGORY = 'Gastos imprevistos'
NON_OPERATIONAL_EXPENSE_CATEGORIES = {
    DEBT_CATEGORY,
    'Ahorro / Inversión',
    'Inversiones',
    'Transferencia',
}


def norm_desc(s: str) -> str:
    s = (s or '').strip().lower()
    s = re.sub(r'\s+', ' ', s)
    return s


def norm_text(value) -> str:
    return str(value or '').strip()


def coerce_date(value):
    if hasattr(value, 'date'):
        value = value.date()
    return value if isinstance(value, date) else None


def month_key(value) -> str | None:
    value = coerce_date(value)
    return value.strftime('%Y-%m') if value else None


def safe_row_sample(row, f, cat, typ, amt, method, flow) -> dict:
    sample = {
        'row': row,
        'date': coerce_date(f).isoformat() if coerce_date(f) else None,
        'category': norm_text(cat),
        'type': norm_text(typ),
        'amount': round(float(amt), 2),
        'payment_method': norm_text(method),
        'flow_type': norm_text(flow),
    }
    return {k: v for k, v in sample.items() if v not in (None, '')}


def canonical_sets(wb):
    income = []
    ws_i = wb['Ingresos']
    for r in range(3, 400):
        v = ws_i.cell(r, 1).value
        if not v:
            continue
        s = str(v).strip()
        if s.upper().startswith('TOTAL'):
            break
        income.append(s)

    expense = []
    ws_g = wb['Gastos']
    for r in range(3, 500):
        v = ws_g.cell(r, 1).value
        if not v:
            continue
        s = str(v).strip()
        if s.upper().startswith('TOTAL'):
            break
        expense.append(s)

    types = set()
    if 'Catalogos' in wb.sheetnames:
        ws_c = wb['Catalogos']
        for r in range(2, 300):
            v = ws_c.cell(r, 1).value
            if not v:
                continue
            types.add(str(v).strip())

    return set(income), set(expense), types


def run_audit(xlsx: Path) -> dict:
    wb = load_workbook(xlsx, data_only=True)
    ws = wb['Transacciones']
    income_set, expense_set, valid_types = canonical_sets(wb)

    rows = []
    last_data_row = 2
    for r in range(3, ws.max_row + 1):
        vals = [ws.cell(r, c).value for c in range(1, 9)]
        if any(v not in (None, '') for v in vals):
            last_data_row = r
            rows.append((r, vals))

    missing_required = []
    invalid_types = []
    invalid_categories = []
    zero_amount = []
    negative_amount = []
    outlier_dates = []
    debt_adjustment_rows = []
    operational_expense_by_month = defaultdict(float)
    gastos_imprevistos_by_month = defaultdict(float)

    strict = defaultdict(list)
    strict_cfo = defaultdict(list)
    semantic = defaultdict(list)

    for r, vals in rows:
        f, desc, cat, typ, amt, method, note, flow = vals

        if any(v in (None, '') for v in [f, desc, cat, typ, amt]):
            missing_required.append(r)
            continue

        typ_s = str(typ).strip()
        cat_s = str(cat).strip()

        if valid_types and typ_s not in valid_types:
            invalid_types.append({'row': r, 'type': typ_s})

        if typ_s == 'Ingreso' and cat_s not in income_set:
            invalid_categories.append({'row': r, 'type': typ_s, 'category': cat_s})
        elif typ_s == 'Gasto' and cat_s not in expense_set:
            invalid_categories.append({'row': r, 'type': typ_s, 'category': cat_s})

        try:
            amt_f = float(amt)
        except Exception:
            continue

        if amt_f == 0:
            zero_amount.append(r)
        if amt_f < 0:
            negative_amount.append(safe_row_sample(r, f, cat_s, typ_s, amt_f, method, flow))

        f_date = coerce_date(f)
        if isinstance(f_date, date):
            if f_date < date(2024, 1, 1) or f_date > date(2028, 12, 31):
                outlier_dates.append({'row': r, 'date': f_date.isoformat()})

        dnorm = norm_desc(str(desc))
        method_s = str(method or '').strip()
        flow_s = norm_text(flow)

        if cat_s == DEBT_CATEGORY and (typ_s == 'Ajuste' or flow_s == 'Ajuste'):
            debt_adjustment_rows.append(safe_row_sample(r, f_date, cat_s, typ_s, amt_f, method, flow_s))

        row_month = month_key(f_date)
        if row_month and flow_s == OPERATIONAL_EXPENSE_FLOW and cat_s not in NON_OPERATIONAL_EXPENSE_CATEGORIES:
            operational_expense_by_month[row_month] += amt_f
            if cat_s == GASTOS_IMPREVISTOS_CATEGORY:
                gastos_imprevistos_by_month[row_month] += amt_f

        strict[(f_date, dnorm, typ_s, round(amt_f, 2), method_s)].append(r)
        strict_cfo[(f_date, dnorm, typ_s, round(amt_f, 2))].append(r)
        semantic[(f_date, dnorm, round(amt_f, 2))].append(r)

    strict_dups = {str(k): v for k, v in strict.items() if len(v) > 1}
    strict_cfo_dups = {str(k): v for k, v in strict_cfo.items() if len(v) > 1}
    semantic_dups = {str(k): v for k, v in semantic.items() if len(v) > 1}
    latest_month = max(operational_expense_by_month, default=None)
    complete_months = [
        m for m in operational_expense_by_month
        if m != latest_month and operational_expense_by_month[m] > 0
    ]
    total_operational_expense_complete = sum(operational_expense_by_month[m] for m in complete_months)
    total_gastos_imprevistos_complete = sum(gastos_imprevistos_by_month[m] for m in complete_months)
    gastos_imprevistos_share_complete = (
        total_gastos_imprevistos_complete / total_operational_expense_complete
        if total_operational_expense_complete else 0
    )
    gastos_imprevistos_concentration = []
    if gastos_imprevistos_share_complete > GASTOS_IMPREVISTOS_CONCENTRATION_THRESHOLD:
        gastos_imprevistos_concentration.append({
            'period': 'complete_months_excluding_latest_partial',
            'excluded_month': latest_month,
            'category': GASTOS_IMPREVISTOS_CATEGORY,
            'amount': round(total_gastos_imprevistos_complete, 2),
            'operational_expense': round(total_operational_expense_complete, 2),
            'share': round(gastos_imprevistos_share_complete, 4),
            'threshold': GASTOS_IMPREVISTOS_CONCENTRATION_THRESHOLD,
        })

    return {
        'file': str(xlsx),
        'audited_at': datetime.now().isoformat(timespec='seconds'),
        'last_data_row': last_data_row,
        'rows_with_data': len(rows),
        'counts': {
            'missing_required': len(missing_required),
            'invalid_types': len(invalid_types),
            'invalid_categories': len(invalid_categories),
            'zero_amount': len(zero_amount),
            'negative_amount': len(negative_amount),
            'debt_adjustment_rows': len(debt_adjustment_rows),
            'gastos_imprevistos_concentration_warnings': len(gastos_imprevistos_concentration),
            'outlier_dates': len(outlier_dates),
            'strict_duplicates': len(strict_dups),
            'strict_cfo_duplicates': len(strict_cfo_dups),
            'semantic_duplicates': len(semantic_dups),
        },
        'samples': {
            'invalid_categories': invalid_categories[:50],
            'invalid_types': invalid_types[:50],
            'negative_amount_rows': [row['row'] for row in negative_amount[:50]],
            'negative_amount_issues': negative_amount[:50],
            'debt_adjustment_rows': debt_adjustment_rows[:50],
            'gastos_imprevistos_concentration': gastos_imprevistos_concentration,
            'strict_cfo_duplicate_groups': list(strict_cfo_dups.items())[:50],
        },
    }


def main():
    ap = argparse.ArgumentParser(description='Audit Finanzas_Personales workbook integrity')
    ap.add_argument('--xlsx', default=str(DEFAULT_XLSX))
    ap.add_argument('--out-json', default='')
    args = ap.parse_args()

    report = run_audit(Path(args.xlsx).expanduser())
    print(json.dumps(report['counts'], ensure_ascii=False, indent=2))

    if args.out_json:
        out = Path(args.out_json).expanduser()
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
        print(f'Wrote report: {out}')


if __name__ == '__main__':
    main()
