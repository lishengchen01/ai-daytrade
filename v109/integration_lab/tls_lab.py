"""Synthetic TLS 1.3 integration experiment, not a production service.

Only test-generated certificates and artificial audits. No iPhone enrollment,
live scanner connection, market requests, persistence or broker operations.
"""
import hashlib
import hmac
import json
import secrets
import ssl
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, parse_qs
from v1071.strategy import TW
from v109.integration_lab.retention_gate import EphemeralCandidateGate

DIRECTIONS={"all","long","short"}

class LabAccess:
    def __init__(self, fingerprint, *, wall=lambda:datetime.now(TW), monotonic=time.monotonic):
        if not isinstance(fingerprint,str) or len(fingerprint)!=64 or any(c not in "0123456789abcdef" for c in fingerprint):
            raise ValueError("test certificate fingerprint required")
        self._fingerprint=fingerprint
        self._mono=monotonic
        self._gate=EphemeralCandidateGate(wall=wall,monotonic=monotonic)
        self._lock=threading.RLock()
        self._epoch=None
        self._challenge=None

    def enable_fixture(self):
        """Test hook, never an actual licensing or device-enrollment proof."""
        with self._lock:
            self._challenge=None
            self._epoch=self._gate.authorize(retention_verified=True,private_read_verified=True)

    def revoke(self):
        with self._lock:
            self._epoch=None
            self._challenge=None
            self._gate.revoke()

    def close(self):
        with self._lock:
            self.revoke()
            self._gate.close()

    def accept_fixture_audit(self, envelope, *, day_verified=False, health_verified=False):
        # Receive already completed synthetic audit only. Never call scanner.
        with self._lock:
            if not isinstance(envelope,dict) or envelope.get("mode")!="synthetic-only":
                self._gate.revoke()
                self._epoch=None
                self._challenge=None
                return "authorization_blocked"
            return self._gate.ingest(envelope.get("audit"),epoch=self._epoch,
                    trading_day_verified=day_verified,data_health_verified=health_verified)

    def _allowed(self, peer):
        return self._epoch is not None and isinstance(peer,str) and hmac.compare_digest(peer,self._fingerprint)

    def issue(self, peer, direction):
        with self._lock:
            if not self._allowed(peer) or direction not in DIRECTIONS:
                return 403,{"error":"access_blocked"}
            nonce=secrets.token_urlsafe(32)
            # One outstanding challenge, bounded lifetime; newer challenge supersedes old.
            self._challenge=(nonce,direction,self._mono(),self._epoch)
            return 200,{"mode":"synthetic-only","nonce":nonce,"valid_for_seconds":10}

    def read(self, peer, direction, nonce):
        with self._lock:
            if not self._allowed(peer) or direction not in DIRECTIONS:
                return 403,{"error":"access_blocked"}
            c=self._challenge
            if c is None or not isinstance(nonce,str) or not hmac.compare_digest(c[0],nonce):
                return 403,{"error":"challenge_blocked"}
            # Consume before any response; no reuse even on wrong direction.
            self._challenge=None
            if c[1]!=direction or c[3] is not self._epoch or not 0<=self._mono()-c[2]<10:
                return 403,{"error":"challenge_blocked"}
            # Test hooks only; actual health/authorization events must be supplied by
            # trusted sources in a future production design.
            raw=self._gate.read(epoch=self._epoch,owner_verified=True,read_allowed=True,
                               trading_day_verified=True,data_health_verified=True,direction=direction)
            return 200,dict(raw,mode="synthetic-only")

def make_tls_lab(access, *, server_cert, server_key, test_ca):
    """No CLI and no production endpoint. Caller must supply throwaway lab files."""
    context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version=ssl.TLSVersion.TLSv1_3
    context.load_cert_chain(server_cert,server_key)
    context.load_verify_locations(cafile=test_ca)
    context.verify_mode=ssl.CERT_REQUIRED
    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            self.request.settimeout(3)
            super().setup()
        def log_message(self,*_): pass
        def reply(self,status,payload):
            body=json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type","application/json")
            self.send_header("Cache-Control","no-store")
            self.send_header("X-Content-Type-Options","nosniff")
            self.send_header("Content-Length",str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        def do_GET(self):
            if self.headers.get("Host")!="127.0.0.1:"+str(self.server.server_port) or self.headers.get("Origin") is not None:
                return self.reply(403,{"error":"lab_host_or_origin_blocked"})
            u=urlsplit(self.path)
            q=parse_qs(u.query,keep_blank_values=True)
            if set(q)!={"direction"} or len(q["direction"])!=1 or q["direction"][0] not in DIRECTIONS:
                return self.reply(400,{"error":"invalid_query"})
            peer=self.connection.getpeercert(binary_form=True)
            if not peer:
                return self.reply(403,{"error":"client_certificate_required"})
            fp=hashlib.sha256(peer).hexdigest()
            if u.path=="/challenge":
                return self.reply(*access.issue(fp,q["direction"][0]))
            if u.path=="/read":
                values=self.headers.get_all("X-Lab-Nonce") or []
                if len(values)!=1:
                    return self.reply(403,{"error":"challenge_blocked"})
                return self.reply(*access.read(fp,q["direction"][0],values[0]))
            return self.reply(404,{"error":"lab_route_only"})
        def do_POST(self): self.reply(405,{"error":"read_only"})
    server=ThreadingHTTPServer(("127.0.0.1",0),Handler)
    try:
        server.socket=context.wrap_socket(server.socket,server_side=True)
    except Exception:
        server.server_close()
        raise
    return server
