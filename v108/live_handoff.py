"""Candidate: owner-only, volatile, short-lived notification backup.
No market calls, history, disk writes, or public endpoint for publication.
The separate loopback listener must never be included in the HTTPS tunnel.
"""
from datetime import datetime
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, HTTPServer
import hashlib
import hmac
import json
import math
from pathlib import Path
import re
import secrets
import threading
import time

PORT = 8788
MAX_AGE = 90.0
MAX_BODY = 2048
MAX_ROWS = 20
MARKER = "live-handoff-v1.json"
HEX32 = re.compile(r"[0-9a-f]{32}")
HEX64 = re.compile(r"[0-9a-f]{64}")
DIRECTIONS = {"LONG_CONDITIONS", "SHORT_CONDITIONS"}


def bridge_token(root):
    try:
        p = Path(root) / MARKER
        if p.stat().st_size > 1024:
            return None
        cfg = json.loads(p.read_text(encoding="utf-8"))
        if (isinstance(cfg, dict) and cfg.get("schema") == "live-handoff-v1"
            and cfg.get("owner_approved") is True and cfg.get("enabled") is True
            and isinstance(cfg.get("token"), str) and HEX64.fullmatch(cfg["token"])):
            return cfg["token"]
    except (OSError, ValueError, TypeError):
        pass
    return None


def attach_lookup(payload, root):
    """Optional, opaque reference only. Never changes signalId or issuedAt."""
    if bridge_token(root):
        return {**payload, "handoffId": secrets.token_hex(16)}
    return payload


def publish_accepted(payload, fingerprint, root):
    """Best effort AFTER provider accepts exactly one delivery. No retry."""
    token = bridge_token(root)
    if not token or not isinstance(payload.get("handoffId"), str):
        return False
    body = json.dumps({
        "lookup": payload["handoffId"],
        "symbol": payload.get("symbol"),
        "direction": payload.get("direction"),
        "issuedAt": payload.get("issuedAt"),
        "profile": payload.get("strategyProfile", "A"),
        "fingerprint": fingerprint,
    }, separators=(",", ":")).encode("utf-8")
    conn = HTTPConnection("127.0.0.1", PORT, timeout=0.4)
    try:
        conn.request("POST", "/ingest", body=body, headers={
            "Authorization": "Bearer " + token,
            "Content-Type": "application/json",
        })
        return conn.getresponse().status == 204
    except (OSError, ValueError):
        return False
    finally:
        conn.close()


class VolatileHandoff:
    """Thread-safe bounded memory; fail closed on revocation and time reversal."""
    def __init__(self, binding, *, wall=time.time, monotonic=time.monotonic):
        self._binding = binding
        self._wall, self._mono = wall, monotonic
        self._rows = {}
        self._lock = threading.RLock()
        self._last_wall = None

    def _prune_locked(self):
        wall, mono = self._wall(), self._mono()
        try:
            bound = self._binding()
        except Exception:
            bound = None
        if (not math.isfinite(wall) or not math.isfinite(mono) or
            self._last_wall is not None and wall < self._last_wall):
            self._rows.clear()
            return None, wall, mono
        self._last_wall = wall
        if not isinstance(bound, str) or not HEX64.fullmatch(bound):
            bound = None
            self._rows.clear()
        self._rows = {k: v for k, v in self._rows.items()
                      if bound and v[2] == bound and v[3] <= wall < v[3]+MAX_AGE and mono < v[4]}
        return bound, wall, mono

    def purge(self):
        with self._lock:
            if self._rows:
                self._prune_locked()

    def put(self, row):
        keys = {"lookup", "symbol", "direction", "issuedAt", "profile", "fingerprint"}
        if not isinstance(row, dict) or set(row) != keys:
            return False
        if (not isinstance(row["lookup"], str) or not HEX32.fullmatch(row["lookup"])
            or not isinstance(row["symbol"], str) or not re.fullmatch(r"[0-9]{4,6}", row["symbol"])
            or not isinstance(row["direction"], str) or row["direction"] not in DIRECTIONS
            or not isinstance(row["profile"], str) or row["profile"] not in {"A", "B"}
            or not isinstance(row["fingerprint"], str) or not HEX64.fullmatch(row["fingerprint"])
            or not isinstance(row["issuedAt"], str)):
            return False
        try:
            t = datetime.fromisoformat(row["issuedAt"].replace("Z", "+00:00"))
            if t.tzinfo is None:
                return False
            issued = t.timestamp()
        except (ValueError, OverflowError, OSError):
            return False
        with self._lock:
            bound, wall, mono = self._prune_locked()
            if not bound or not hmac.compare_digest(bound, row["fingerprint"]):
                return False
            age = wall - issued
            if not 0 <= age < MAX_AGE or row["lookup"] in self._rows:
                return False
            # No payload, endpoint, fingerprint, or lookup returned to browser.
            detail = {"symbol": row["symbol"], "direction": row["direction"],
                      "issued": int(issued * 1000), "profile": row["profile"],
                      "providerAccepted": True}
            if len(self._rows) >= MAX_ROWS:
                self._rows.pop(next(iter(self._rows)))
            self._rows[row["lookup"]] = (detail, row["lookup"], bound, issued, mono + MAX_AGE-age)
            return True

    def get(self, lookup, endpoint):
        if not isinstance(lookup, str) or not HEX32.fullmatch(lookup):
            return None
        if not isinstance(endpoint, str) or not 1 <= len(endpoint) <= 4096:
            return None
        with self._lock:
            bound, _, _ = self._prune_locked()
            try:
                fingerprint = hashlib.sha256(endpoint.encode("utf-8")).hexdigest()
            except UnicodeError:
                return None
            if not bound or not hmac.compare_digest(fingerprint, bound):
                return None
            row = self._rows.get(lookup)
            return dict(row[0]) if row else None

    def clear(self):
        with self._lock:
            self._rows.clear()


def start_loopback(root, token, binding, *, port=PORT):
    """Separate ingress (127.0.0.1 only), not mounted on existing proxy."""
    store = VolatileHandoff(binding)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass
        def setup(self):
            self.request.settimeout(0.5)
            super().setup()
        def _status(self, code):
            self.send_response(code)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", "0")
            self.end_headers()
        def do_POST(self):
            if self.path != "/ingest" or self.headers.get("Origin") is not None:
                return self._status(404)
            if (bridge_token(root) != token or
                not hmac.compare_digest(self.headers.get("Authorization", ""), "Bearer "+token)):
                return self._status(401)
            try:
                n = int(self.headers.get("Content-Length", "0"))
                if not 0 < n <= MAX_BODY or self.headers.get("Transfer-Encoding"):
                    return self._status(400)
                data = self.rfile.read(n)
                if len(data) != n:
                    return self._status(400)
                row = json.loads(data)
            except (ValueError, OSError):
                return self._status(400)
            return self._status(204 if store.put(row) else 400)

    server = HTTPServer(("127.0.0.1", port), Handler)
    stop = threading.Event()
    def sweep():
        while not stop.wait(1.0):
            store.purge()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    threading.Thread(target=sweep, daemon=True).start()
    def close():
        stop.set()
        server.shutdown()
        server.server_close()
        store.clear()
    return store, close, server.server_port
