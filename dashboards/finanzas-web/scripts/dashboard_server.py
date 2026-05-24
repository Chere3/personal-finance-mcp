#!/usr/bin/env python3
from __future__ import annotations

import argparse
import glob
import json
import os
import shutil
import subprocess
import sys
import threading
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXPORT_SCRIPT = ROOT / 'scripts' / 'export_excel_to_json.py'
JSON_PATH = ROOT / 'data' / 'transacciones.json'
JSON_BAK = ROOT / 'data' / '.transacciones.json.bak'
_DEFAULT_XLSX = Path.home() / 'Library/CloudStorage/OneDrive-Personal/Documentos/Finanzas_Personales_2026.xlsx'

# Set in main() after arg parsing
_xlsx_path: Path = _DEFAULT_XLSX

_state: dict = {
    'xlsx_mtime': None,
    'json_mtime': None,
    'stale': False,
    'stale_seconds': 0,
    'last_refresh_ok': None,
    'last_error': None,
    'last_refresh_at': None,
}
_state_lock = threading.Lock()
_refresh_lock = threading.Lock()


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


def _has_lock_file(xlsx: Path) -> bool:
    parent = xlsx.parent
    name = xlsx.name
    stem = xlsx.stem
    patterns = [
        str(parent / f'.~lock.{name}*'),
        str(parent / f'~${stem[2:]}.xlsx'),
        str(parent / f'~${name}'),
    ]
    return any(glob.glob(p) for p in patterns)


def _mtime_of(path: Path) -> float | None:
    try:
        return path.stat().st_mtime
    except FileNotFoundError:
        return None


def _fmt_mtime(ts: float | None) -> str | None:
    if ts is None:
        return None
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()


def _run_export(xlsx: Path) -> tuple[bool, str | None]:
    """Run export script. Returns (ok, error_msg)."""
    cmd = [sys.executable, str(EXPORT_SCRIPT), '--xlsx', str(xlsx)]
    try:
        proc = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True, timeout=120)
    except subprocess.TimeoutExpired:
        return False, 'Timeout al exportar Excel → JSON'
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or '').strip()
        return False, f'export_excel_to_json.py (code {proc.returncode}): {err}'
    return True, None


def _maybe_refresh() -> bool:
    """Check mtime and refresh if needed. Returns True if data is stale."""
    xlsx = _xlsx_path

    xlsx_mtime = _mtime_of(xlsx)
    if xlsx_mtime is None:
        err = f'Excel no encontrado: {xlsx}'
        with _state_lock:
            _state['last_error'] = err
            _state['last_refresh_ok'] = False
            _state['stale'] = True
        return True

    json_mtime = _mtime_of(JSON_PATH)

    with _state_lock:
        _state['xlsx_mtime'] = xlsx_mtime
        _state['json_mtime'] = json_mtime

    if json_mtime is not None and json_mtime >= xlsx_mtime:
        with _state_lock:
            _state['stale'] = False
            _state['stale_seconds'] = 0
        return False

    # xlsx is newer than json → try to refresh
    if not _refresh_lock.acquire(blocking=False):
        # Another thread is already refreshing; serve current state
        with _state_lock:
            return _state.get('stale', True)

    try:
        stale_seconds = int(xlsx_mtime - (json_mtime or 0))

        if _has_lock_file(xlsx):
            with _state_lock:
                _state['stale'] = True
                _state['stale_seconds'] = stale_seconds
                _state['last_error'] = f'Excel abierto (lock detectado). Stale {stale_seconds}s.'
            return True

        if JSON_PATH.exists():
            shutil.copy2(JSON_PATH, JSON_BAK)

        ok, err = _run_export(xlsx)
        now = datetime.now(tz=timezone.utc).isoformat()

        with _state_lock:
            _state['last_refresh_ok'] = ok
            _state['last_refresh_at'] = now
            if ok:
                _state['last_error'] = None
                _state['stale'] = False
                _state['stale_seconds'] = 0
                _state['json_mtime'] = _mtime_of(JSON_PATH)
            else:
                _state['last_error'] = err
                _state['stale'] = True
                _state['stale_seconds'] = stale_seconds

        return not ok
    finally:
        _refresh_lock.release()


class DashboardHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def _write_json(self, status: int, payload: dict, extra_headers: dict | None = None):
        body = json.dumps(payload, ensure_ascii=False).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _serve_json_file(self, extra_headers: dict | None = None):
        if not JSON_PATH.exists():
            self._write_json(
                HTTPStatus.NOT_FOUND,
                {'ok': False, 'error': 'transacciones.json no encontrado'},
            )
            return
        try:
            data = JSON_PATH.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(data)))
            self.send_header('Cache-Control', 'no-cache')
            if extra_headers:
                for k, v in extra_headers.items():
                    self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)
        except Exception as e:
            self._write_json(HTTPStatus.INTERNAL_SERVER_ERROR, {'ok': False, 'error': str(e)})

    def _handle_transacciones(self):
        try:
            stale = _maybe_refresh()
        except Exception as e:
            stale = True
            with _state_lock:
                _state['last_error'] = str(e)

        extra = {}
        if stale:
            secs = _state.get('stale_seconds', 0)
            extra['X-Finanzas-Stale'] = f'true; stale_minutes={round(secs / 60, 1)}'

        self._serve_json_file(extra_headers=extra or None)

    def _handle_status(self):
        xlsx = _xlsx_path
        xlsx_mtime = _mtime_of(xlsx)
        json_mtime = _mtime_of(JSON_PATH)

        if xlsx_mtime is not None and json_mtime is not None:
            stale_seconds = max(0, int(xlsx_mtime - json_mtime))
        elif xlsx_mtime is not None:
            stale_seconds = 9999
        else:
            stale_seconds = 0

        with _state_lock:
            last_refresh_ok = _state.get('last_refresh_ok')
            last_error = _state.get('last_error')

        if xlsx_mtime is None and last_error is None:
            last_error = f'Excel no encontrado: {xlsx}'

        self._write_json(HTTPStatus.OK, {
            'xlsx_path': str(xlsx),
            'xlsx_mtime': _fmt_mtime(xlsx_mtime),
            'json_mtime': _fmt_mtime(json_mtime),
            'stale_seconds': stale_seconds,
            'last_refresh_ok': last_refresh_ok,
            'last_error': last_error,
        })

    def do_GET(self):
        path = self.path.split('?')[0]
        if path in ('/api/transacciones', '/data/transacciones.json'):
            self._handle_transacciones()
            return
        if path == '/api/finanzas/status':
            self._handle_status()
            return
        super().do_GET()

    def do_POST(self):
        if self.path.rstrip('/') != '/refresh':
            self._write_json(HTTPStatus.NOT_FOUND, {'ok': False, 'error': 'Not found'})
            return

        if not EXPORT_SCRIPT.exists():
            self._write_json(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                {'ok': False, 'error': f'No existe el script: {EXPORT_SCRIPT}'},
            )
            return

        if JSON_PATH.exists():
            shutil.copy2(JSON_PATH, JSON_BAK)

        ok, err = _run_export(_xlsx_path)
        now = datetime.now(tz=timezone.utc).isoformat()

        with _state_lock:
            _state['last_refresh_ok'] = ok
            _state['last_refresh_at'] = now
            _state['last_error'] = err
            if ok and JSON_PATH.exists():
                _state['json_mtime'] = _mtime_of(JSON_PATH)

        if not ok:
            self._write_json(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                {'ok': False, 'error': err or 'Falló export_excel_to_json.py'},
            )
            return

        self._write_json(HTTPStatus.OK, {'ok': True, 'message': 'Exportación completada'})

    def log_message(self, fmt, *args):
        # Suppress noisy access log for status polls
        path = args[0] if args else ''
        if '/api/finanzas/status' in str(path):
            return
        super().log_message(fmt, *args)


def main():
    global _xlsx_path

    parser = argparse.ArgumentParser(description='Finance dashboard server con auto-refresh')
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=8787)
    parser.add_argument('--xlsx', help='Ruta al .xlsx (sobreescribe env FINANZAS_XLSX / config.json / default)')
    args = parser.parse_args()

    _xlsx_path = resolve_xlsx_path(args.xlsx)

    print(f'xlsx_path  : {_xlsx_path}')
    if not _xlsx_path.exists():
        print(f'ADVERTENCIA: Excel no encontrado en {_xlsx_path}', file=sys.stderr)

    httpd = ThreadingHTTPServer((args.host, args.port), DashboardHandler)
    print(f'Serving    : http://{args.host}:{args.port}  (root: {ROOT})')
    print('Endpoints  :')
    print('  GET  /data/transacciones.json  -> auto-refresh si xlsx más nuevo')
    print('  GET  /api/transacciones        -> ídem')
    print('  GET  /api/finanzas/status      -> estado de sincronización')
    print('  POST /refresh                  -> forzar exportación')
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == '__main__':
    main()
