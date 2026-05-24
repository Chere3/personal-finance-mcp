#!/usr/bin/env python3
import os
import requests
import json
import openpyxl
from datetime import datetime
from pathlib import Path

NOTION_API_KEY = os.environ.get("NOTION_KEY")
if not NOTION_API_KEY:
    raise SystemExit("Set NOTION_KEY env var (see .env.example)")
NOTION_VERSION = "2022-06-28"
HEADERS = {
    "Authorization": f"Bearer {NOTION_API_KEY}",
    "Notion-Version": NOTION_VERSION,
    "Content-Type": "application/json"
}

EXCEL_PATH = Path(os.environ.get(
    "FINANZAS_XLSX",
    str(Path.home() / "Library/CloudStorage/OneDrive-Personal/Documentos/Finanzas_Personales_2026.xlsx"),
))
RESUMEN_DB_ID = os.environ.get("NOTION_RESUMEN_DB_ID")
if not RESUMEN_DB_ID:
    raise SystemExit("Set NOTION_RESUMEN_DB_ID env var")

def read_finanzas():
    """Read finanzas from Excel"""
    try:
        wb = openpyxl.load_workbook(EXCEL_PATH)
        ws = wb["Transacciones"]
        
        ingresos = 0
        gastos = 0
        
        for row in ws.iter_rows(min_row=2, values_only=True):
            if row[0] is None:
                continue
            fecha, concepto, categoria, monto = row[0], row[1], row[2], row[3]
            
            if monto is None:
                continue
            
            # Check if current month
            if isinstance(fecha, str) or fecha is None:
                continue
            
            if fecha.month == datetime.now().month:
                if categoria and "Ingreso" in str(categoria):
                    ingresos += float(monto)
                else:
                    gastos += float(monto)
        
        return ingresos, gastos
    except Exception as e:
        print(f"❌ Error reading Excel: {e}")
        return 0, 0

def update_resumen_mensual():
    """Update Resumen Mensual in Notion"""
    ingresos, gastos = read_finanzas()
    
    # Create/update this month's entry
    today = datetime.now().isoformat().split("T")[0]
    month_start = datetime.now().replace(day=1).isoformat().split("T")[0]
    
    url = "https://api.notion.com/v1/pages"
    payload = {
        "parent": {"database_id": RESUMEN_DB_ID},
        "properties": {
            "Name": {"title": [{"text": {"content": f"Mayo 2026"}}]},
            "Mes": {"date": {"start": month_start}},
            "Ingresos": {"number": ingresos},
            "Gastos": {"number": abs(gastos)}
        }
    }
    
    response = requests.post(url, headers=HEADERS, json=payload)
    
    if "id" in response.json():
        print(f"✅ Resumen actualizado:")
        print(f"   Ingresos: ${ingresos:.2f}")
        print(f"   Gastos: ${abs(gastos):.2f}")
        print(f"   Balance: ${ingresos - abs(gastos):.2f}")
    else:
        print(f"❌ Error: {response.json().get('message', 'Unknown')}")

if __name__ == "__main__":
    print("💰 Syncing Finanzas to Notion...\n")
    update_resumen_mensual()
    print("\n✅ Finanzas sync complete!")
