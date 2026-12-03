"""GUI backend: a small local web server driving viewer.html.

Binds to 127.0.0.1 by default and protects every API call with a random
session token (passed once in the URL), so other users/sites cannot drive it.
"""

from __future__ import annotations

import json
import secrets
import tempfile
import threading
import traceback
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .. import TOOL_NAME, __version__
from ..client import ApiError, PrismClient
from ..collect import collect
from ..export import (default_filename, tabs_payload, viewer_template, write_csv, write_html, write_json,
                      write_xlsx)
from ..health import run_checks
from ..prefs import DEFAULTS
from ..prefs import load as load_prefs
from ..prefs import save as save_prefs
from ..secret import decrypt
from ..tabs import build_tabs


class State:
    def __init__(self):
        self.lock = threading.Lock()
        self.inventory: dict | None = None
        self.tabs: dict | None = None
        self.prefs = load_prefs()
        self.options = {"exclude_annotations": False, "exclude_tags": False}
        self.job = {"running": False, "log": [], "error": None, "done": False}

    def rebuild(self):
        health = run_checks(self.inventory, self.prefs)
        self.tabs = build_tabs(self.inventory, health, **self.options)


def _collect_job(state: State, params: dict) -> None:
    def progress(msg):
        with state.lock:
            state.job["log"].append(msg)
    try:
        pwd = decrypt(params.get("password") or "")
        key = (params.get("apikey") or "").strip() or None
        client = PrismClient(params["server"], params.get("user") or None, pwd, key,
                             verify_ssl=(params.get("cacert") or True) if params.get("verify", True) else False, timeout=int(params.get("timeout") or 60),
                             progress=progress)
        inv = collect(client, api=params.get("api") or "auto", with_stats=not params.get("nostats"))
        with state.lock:
            state.inventory = inv
            state.options = {"exclude_annotations": bool(params.get("exclude_annotations")),
                             "exclude_tags": bool(params.get("exclude_tags"))}
            state.rebuild()
            state.job.update(running=False, done=True)
    except ApiError as exc:
        with state.lock:
            state.job.update(running=False, error=str(exc))
    except Exception as exc:  # noqa: BLE001
        with state.lock:
            state.job.update(running=False, error=f"{type(exc).__name__}: {exc}")
            state.job["log"].append(traceback.format_exc(limit=3))


def make_handler(state: State, token: str):
    class H(BaseHTTPRequestHandler):
        server_version = f"{TOOL_NAME}/{__version__}"

        def log_message(self, *a):
            pass

        def _json(self, code, obj):
            body = json.dumps(obj, default=str).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _authed(self, q) -> bool:
            return secrets.compare_digest(self.headers.get("X-Token", "") or q.get("t", ""), token)

        def do_GET(self):  # noqa: N802
            u = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            if u.path in ("/", "/index.html"):
                html = viewer_template().encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(html)))
                self.end_headers()
                self.wfile.write(html)
                return
            if not self._authed(q):
                return self._json(403, {"error": "bad or missing session token - reopen the URL printed by 'ahvtools gui'"})
            if u.path == "/api/status":
                with state.lock:
                    return self._json(200, {**state.job, "has_data": state.tabs is not None,
                                            "version": __version__})
            if u.path == "/api/data":
                with state.lock:
                    if not state.tabs:
                        return self._json(404, {"error": "no data"})
                    return self._json(200, tabs_payload(state.tabs, state.inventory["source"], state.inventory["errors"]))
            if u.path == "/api/prefs":
                return self._json(200, {"prefs": state.prefs, "defaults": DEFAULTS})
            if u.path == "/api/export":
                return self._export(q)
            return self._json(404, {"error": "not found"})

        def do_POST(self):  # noqa: N802
            u = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            if not self._authed(q):
                return self._json(403, {"error": "bad token"})
            n = int(self.headers.get("Content-Length", 0) or 0)
            body = json.loads(self.rfile.read(n) or b"{}")
            if u.path == "/api/connect":
                with state.lock:
                    if state.job["running"]:
                        return self._json(409, {"error": "collection already running"})
                    state.job = {"running": True, "log": [], "error": None, "done": False}
                threading.Thread(target=_collect_job, args=(state, body), daemon=True).start()
                return self._json(202, {"ok": True})
            if u.path == "/api/prefs":
                with state.lock:
                    for k, v in (body.get("prefs") or {}).items():
                        if k in DEFAULTS:
                            state.prefs[k] = type(DEFAULTS[k])(v)
                    save_prefs(state.prefs)
                    if state.inventory:
                        state.rebuild()
                return self._json(200, {"ok": True, "prefs": state.prefs})
            return self._json(404, {"error": "not found"})

        def _export(self, q):
            with state.lock:
                if not state.tabs:
                    return self._json(404, {"error": "connect first"})
                tabs = state.tabs
                src, errs, inv = state.inventory["source"], state.inventory["errors"], state.inventory
            fmt = q.get("fmt", "xlsx")
            which = q.get("tab", "all")
            db = q.get("db") == "1"
            if which != "all":
                tabs = {which: tabs[which]} if which in tabs else {}
            # build the file in a private temp dir that is always removed, even on error
            with tempfile.TemporaryDirectory(prefix="ahvexp") as td:
                path, ctype = self._build_export(Path(td), fmt, which, tabs, src, errs, inv, db)
                data = path.read_bytes()
                fname = path.name
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Disposition", f'attachment; filename="{fname}"')
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        @staticmethod
        def _build_export(tmp, fmt, which, tabs, src, errs, inv, db):
            if fmt == "csv" and len(tabs) == 1:
                path = write_csv(tabs, tmp, db_columns=db)[0]
                ctype = "text/csv"
            elif fmt == "csv":
                import zipfile
                files = write_csv(tabs, tmp / "csv", db_columns=db)
                path = tmp / default_filename(src, "zip")
                with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
                    for f in files:
                        z.write(f, f.name)
                ctype = "application/zip"
            elif fmt == "html":
                path = write_html(tabs, tmp / default_filename(src, "html"), src, errs)
                ctype = "text/html"
            elif fmt == "json":
                path = write_json(tabs, tmp / default_filename(src, "json"), src, inventory=inv, errors=errs)
                ctype = "application/json"
            else:
                name = default_filename(src, "xlsx")
                if which != "all":
                    name = name.replace("AHVTools_", f"AHVTools_{which}_")
                path = write_xlsx(tabs, tmp / name, src, db_columns=db, errors=errs)
                ctype = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            return path, ctype

    return H


def serve(host: str = "127.0.0.1", port: int = 0, open_browser: bool = True) -> int:
    state = State()
    token = secrets.token_urlsafe(16)
    srv = ThreadingHTTPServer((host, port), make_handler(state, token))
    url = f"http://{'127.0.0.1' if host in ('0.0.0.0', '') else host}:{srv.server_address[1]}/#t={token}"
    print(f"{TOOL_NAME} {__version__} GUI running at:\n  {url}\nPress Ctrl+C to quit.", flush=True)
    if open_browser:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("bye")
    return 0
