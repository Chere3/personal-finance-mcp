#!/usr/bin/env python3
"""Sync monthly finance summary from Excel to Notion Resumen Mensual DB."""
import sys
import os
import json
import urllib.request
import urllib.error
from collections import defaultdict
from datetime import datetime

NOTION_KEY = os.environ.get("NOTION_KEY")
if not NOTION_KEY:
    raise SystemExit("Set NOTION_KEY env var (see .env.example)")
RESUMEN_DB = os.environ.get("NOTION_RESUMEN_DB_ID")
if not RESUMEN_DB:
    raise SystemExit("Set NOTION_RESUMEN_DB_ID env var")
EXCEL_PATH = os.environ.get(
    "FINANZAS_XLSX",
    os.path.expanduser("~/Library/CloudStorage/OneDrive-Personal/Documentos/Finanzas_Personales_2026.xlsx"),
)
VERSION = "2022-06-28"

def notion_request(method, path, data=None):
    url = f"https://api.notion.com/v1{path}"
    headers = {
        "Authorization": f"Bearer {NOTION_KEY}",
        "Content-Type": "application/json",
        "Notion-Version": VERSION,
    }
    body = json.dumps(data).encode() if data else None
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as e:
        return json.loads(e.read())

def get_monthly_data():
    try:
        import openpyxl
    except ImportError:
        os.system("/usr/bin/python3 -m pip install openpyxl --user -q")
        import openpyxl

    if not os.path.exists(EXCEL_PATH):
        print(f"Excel not found: {EXCEL_PATH}")
        return {}

    wb = openpyxl.load_workbook(EXCEL_PATH, data_only=True)
    ws = wb['Transacciones']
    monthly = defaultdict(lambda: {'ingresos': 0, 'gastos': 0, 'suscripciones': 0, 'inversion': 0})

    for row in ws.iter_rows(min_row=3, values_only=True):
        if not row[0] or not row[4]:
            continue
        fecha, desc, cat, tipo, monto = row[0], row[1], row[2], row[3], row[4]
        flujo = row[7] if len(row) > 7 else ''
        try:
            mes_key = fecha.strftime('%Y-%m')
            monto = float(monto)
            flujo = flujo or ''
            if flujo == 'Ingreso real':
                monthly[mes_key]['ingresos'] += monto
            elif flujo == 'Gasto':
                monthly[mes_key]['gastos'] += monto
                if cat and 'suscripci' in str(cat).lower():
                    monthly[mes_key]['suscripciones'] += monto
            elif 'inversion' in flujo.lower() or 'cajita' in flujo.lower():
                monthly[mes_key]['inversion'] += monto
        except Exception:
            pass
    return dict(monthly)

def get_existing_entries():
    resp = notion_request("POST", f"/databases/{RESUMEN_DB}/query", {})
    existing = {}
    for page in resp.get('results', []):
        mes_prop = page.get('properties', {}).get('Mes', {}).get('select')
        if mes_prop:
            existing[mes_prop['name']] = page['id']
    return existing

def sync():
    monthly = get_monthly_data()
    existing = get_existing_entries()
    updated = 0
    created = 0

    month_names = {
        '01': 'Enero', '02': 'Febrero', '03': 'Marzo', '04': 'Abril',
        '05': 'Mayo', '06': 'Junio', '07': 'Julio', '08': 'Agosto',
        '09': 'Septiembre', '10': 'Octubre', '11': 'Noviembre', '12': 'Diciembre'
    }

    for mes_key, data in sorted(monthly.items()):
        year, month = mes_key.split('-')
        label = f"{month_names[month]} {year}"
        props = {
            "Name": {"title": [{"text": {"content": label}}]},
            "Mes": {"select": {"name": mes_key}},
            "Ingresos Totales": {"number": round(data['ingresos'], 2)},
            "Gastos Totales": {"number": round(data['gastos'], 2)},
            "Suscripciones": {"number": round(data['suscripciones'], 2)},
            "Inversión/Retiro": {"number": round(data['inversion'], 2)},
        }

        if mes_key in existing:
            notion_request("PATCH", f"/pages/{existing[mes_key]}", {"properties": props})
            updated += 1
        else:
            notion_request("POST", "/pages", {"parent": {"database_id": RESUMEN_DB}, "properties": props})
            created += 1

    print(f"Sync done: {created} created, {updated} updated. Months: {list(monthly.keys())}")

if __name__ == "__main__":
    sync()
