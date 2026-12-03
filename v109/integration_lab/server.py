"""Synthetic-only local integration lab. No production entry point or credentials."""
import argparse
import json
import secrets
import threading
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit, parse_qs
from v1071.strategy import TW
from v108.signal_bridge import REQUIRED_CHECKS
from v108.private_candidate_buffer import PrivateCandidateBuffer
from v109.integration_lab.plan_preview import candidate_preview
from v109.integration_lab.manual_guide import scenario_guide

ASSETS = Path(__file__).resolve().parent
NOW = datetime(2026, 11, 30, 10, 0, tzinfo=TW)
GRANTS = dict(retention_allowed=True, trading_day_verified=True, data_health_verified=True)
SCENARIOS = {"filled_long","filled_short","partial_fill","pending_entry","existing_protection","position_expired","position_unverified","qualified_short", "account_blocked", "qualified", "empty", "expired", "data_blocked", "scan_unavailable", "outside", "authorization_blocked"}

def make_snapshot(direction, scenario):
    if scenario not in SCENARIOS:
        raise ValueError("invalid synthetic scenario")
    b = PrivateCandidateBuffer()
    # Fixture deliberately exercises existing real-signal validation internally.
    # Its outer transport always marks it SYNTHETIC; never use as a live source.
    sig = dict(symbol="9999", direction="SHORT_CONDITIONS" if scenario in ("qualified_short","filled_short") else "LONG_CONDITIONS", at=(NOW-timedelta(seconds=10)).isoformat(),
               sample=False, checks={k:True for k in REQUIRED_CHECKS})
    audit = dict(status="completed", verified_signals=[] if scenario=="empty" else [sig])
    if scenario=="scan_unavailable":
        audit["status"]="api_error"
    b.ingest(audit, now=NOW, **dict(GRANTS, data_health_verified=scenario!="data_blocked"))
    clock = NOW + timedelta(seconds=91) if scenario in ("expired","position_expired") else NOW
    if scenario=="outside":
        clock=NOW.replace(hour=14)
    raw=b.read(now=clock,direction=direction,owner_verified=scenario!="authorization_blocked",
               read_allowed=True,**dict(GRANTS,data_health_verified=scenario!="data_blocked"))
    plan = candidate_preview(raw["candidates"][0], account_available=scenario!="account_blocked") if len(raw["candidates"])==1 else None
    return dict(schema="daytrade-integration-lab-v1",mode="synthetic-only",as_of=clock.isoformat(),
                status=raw["status"], candidates=raw["candidates"], plan_status="not_connected",
                approved_lots=0,order_allowed=False, plan_preview=plan,
                manual_guide=scenario_guide(plan,raw["candidates"],scenario,clock))

def make_server():
    token=secrets.token_urlsafe(32)
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass
        def reply(self, status, body, mime):
            self.send_response(status)
            self.send_header("Content-Type",mime)
            self.send_header("Content-Length",str(len(body)))
            self.send_header("Cache-Control","no-store")
            self.send_header("X-Content-Type-Options","nosniff")
            self.send_header("Content-Security-Policy","default-src 'none'; script-src 'self'; connect-src 'self'; style-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
            self.send_header("Referrer-Policy","no-referrer")
            self.end_headers()
            self.wfile.write(body)
        def json_reply(self, status, obj):
            self.reply(status,json.dumps(obj,ensure_ascii=False).encode(),"application/json; charset=utf-8")
        def do_GET(self):
            if self.headers.get("Host") != "127.0.0.1:"+str(self.server.server_port):
                return self.json_reply(403,{"error":"loopback_host_required"})
            u=urlsplit(self.path)
            if u.path in ("/","/client.mjs") and not u.query:
                name="index.html" if u.path=="/" else "client.mjs"
                return self.reply(200,(ASSETS/name).read_bytes(),"text/html; charset=utf-8" if name=="index.html" else "text/javascript; charset=utf-8")
            if u.path!="/api/lab/candidates":
                return self.json_reply(404,{"error":"lab_route_only"})
            supplied=self.headers.get("X-Lab-Token","")
            if not secrets.compare_digest(supplied,token):
                return self.json_reply(403,{"error":"lab_token_required"})
            if self.headers.get("Origin") not in (None,"http://127.0.0.1:"+str(self.server.server_port)):
                return self.json_reply(403,{"error":"origin_blocked"})
            q=parse_qs(u.query,keep_blank_values=True)
            if set(q)!={"direction","scenario"} or any(len(v)!=1 for v in q.values()) or q["direction"][0] not in {"all","long","short"} or q["scenario"][0] not in SCENARIOS:
                return self.json_reply(400,{"error":"invalid_lab_query"})
            self.json_reply(200,make_snapshot(q["direction"][0],q["scenario"][0]))
        def do_POST(self):
            self.json_reply(405,{"error":"read_only"})
    s=ThreadingHTTPServer(("127.0.0.1",0),Handler)
    return s,token

def main():
    s,token=make_server()
    # Random synthetic-only token, emitted only to local lab launcher, not real credential.
    print(json.dumps({"url":"http://127.0.0.1:"+str(s.server_port),"lab_token":token}),flush=True)
    try:
        s.serve_forever()
    finally:
        s.server_close()

if __name__=="__main__":
    main()
