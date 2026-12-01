"""Synthetic-only identity boundary. No market data, Apple enrollment or production CLI."""
import base64
import hashlib
import hmac
import json
import math
import secrets
import ssl
import threading
import time
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from webauthn import (generate_registration_options,verify_registration_response,
    generate_authentication_options,verify_authentication_response,options_to_json)
from webauthn.helpers.structs import (AuthenticatorSelectionCriteria,
    UserVerificationRequirement,PublicKeyCredentialDescriptor)

DIRECTIONS=("all","long","short")
MAX_BODY=32768
ASSETS=Path(__file__).resolve().parent
UI_ROUTES={"/":("browser_lab.html","text/html; charset=utf-8"),
           "/browser-lab.mjs":("browser_lab.mjs","text/javascript; charset=utf-8"),
           "/browser-lab.css":("browser_lab.css","text/css; charset=utf-8")}
class Blocked(Exception): pass
def equal(a,b):
    return isinstance(a,bytes) and isinstance(b,bytes) and hmac.compare_digest(a,b)
def client_context(c):
    try:
        s=c["response"]["clientDataJSON"]
        if not isinstance(s,str) or len(s)>MAX_BODY: raise ValueError()
        d=json.loads(base64.b64decode(s+"="*(-len(s)%4),altchars=b"-_",validate=True))
        if d.get("crossOrigin",False) is not False or "topOrigin" in d: raise ValueError()
    except Exception: raise Blocked() from None

class BrowserLab:
    def __init__(self,pin,clock=time.monotonic):
        if not isinstance(pin,bytes) or len(pin)!=32: raise ValueError("fixture leaf pin")
        self.pin=pin; self.clock=clock; self.lock=threading.RLock()
        self.approved=False; self.credential=None; self.pending=None; self.epoch=0
        self.origin=None; self.user=secrets.token_bytes(32)
    def approve_fixture(self):
        # Trusted local test hook only, never a network route.
        with self.lock:
            if self.approved or self.credential is not None: raise Blocked()
            self.approved=True; self.epoch+=1
    def revoke(self):
        with self.lock:
            self.approved=False; self.credential=None; self.pending=None; self.epoch+=1
    def check(self,peer):
        if not self.approved or not equal(peer,self.pin) or self.origin is None: raise Blocked()
    def new(self,peer,op,direction):
        self.check(peer)
        if (op=="register")!=(self.credential is None): raise Blocked()
        now=self.clock()
        if not math.isfinite(now): raise Blocked()
        challenge=secrets.token_bytes(32)
        self.pending=(challenge,op,direction,now,self.epoch)
        return challenge
    def take(self,peer,op,direction):
        self.check(peer)
        p=self.pending; self.pending=None
        if p is None or p[1:3]!=(op,direction) or p[4]!=self.epoch: raise Blocked()
        age=self.clock()-p[3]
        if not math.isfinite(age) or not 0<=age<60: raise Blocked()
        return p[0]
    def register_options(self,peer):
        with self.lock:
            c=self.new(peer,"register",None)
            return json.loads(options_to_json(generate_registration_options(
                rp_id="127.0.0.1",rp_name="Synthetic Lab",user_name="fixture-owner",
                user_id=self.user,challenge=c,timeout=60000,
                authenticator_selection=AuthenticatorSelectionCriteria(
                    user_verification=UserVerificationRequirement.REQUIRED))))
    def register_finish(self,peer,credential):
        with self.lock:
            c=self.take(peer,"register",None)
            if self.credential is not None: raise Blocked()
            client_context(credential)
            try:
                r=verify_registration_response(credential=credential,expected_challenge=c,
                    expected_rp_id="127.0.0.1",expected_origin=self.origin,require_user_verification=True)
                if r.user_verified is not True: raise Blocked()
                self.credential=(r.credential_id,r.credential_public_key,r.sign_count,r.credential_device_type)
            except Exception: raise Blocked() from None
            return {"mode":"synthetic-only","status":"fixture_registered"}
    def read_options(self,peer,direction):
        with self.lock:
            if direction not in DIRECTIONS: raise Blocked()
            c=self.new(peer,"read",direction)
            return json.loads(options_to_json(generate_authentication_options(
                rp_id="127.0.0.1",challenge=c,timeout=60000,
                allow_credentials=[PublicKeyCredentialDescriptor(id=self.credential[0])],
                user_verification=UserVerificationRequirement.REQUIRED)))
    def read_finish(self,peer,direction,credential):
        with self.lock:
            c=self.take(peer,"read",direction)
            if direction not in DIRECTIONS or self.credential is None: raise Blocked()
            client_context(credential)
            cid,key,count,typ=self.credential
            try:
                r=verify_authentication_response(credential=credential,expected_challenge=c,
                    expected_rp_id="127.0.0.1",expected_origin=self.origin,
                    credential_public_key=key,credential_current_sign_count=count,
                    require_user_verification=True)
                if not equal(r.credential_id,cid) or r.user_verified is not True or r.credential_device_type!=typ:
                    raise Blocked()
                self.credential=(cid,key,r.new_sign_count,typ)
            except Exception: raise Blocked() from None
            return {"mode":"synthetic-only","status":"not_connected","candidates":[],
                    "approved_lots":0,"order_allowed":False}

def make_browser_lab(access,*,server_cert,server_key,test_ca):
    # Exportable throwaway test certificates are NOT hardware identity.
    ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version=ssl.TLSVersion.TLSv1_3
    ctx.load_cert_chain(server_cert,server_key); ctx.load_verify_locations(cafile=test_ca)
    ctx.verify_mode=ssl.CERT_REQUIRED
    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            self.request.settimeout(4); super().setup()
        def log_message(self,*_): pass
        def reply(self,status,obj):
            self.send_bytes(status,json.dumps(obj).encode(),"application/json")
        def send_bytes(self,status,data,mime):
            self.send_response(status)
            for k,v in (("Content-Type",mime),("Cache-Control","no-store, private"),
                        ("X-Content-Type-Options","nosniff"),("Referrer-Policy","no-referrer"),
                        ("Content-Security-Policy","default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"),
                        ("Content-Length",str(len(data)))): self.send_header(k,v)
            self.end_headers(); self.wfile.write(data)
        def do_GET(self):
            try:
                host="127.0.0.1:"+str(self.server.server_port)
                if self.headers.get_all("Host")!=[host] or self.headers.get("Origin") not in (None,"https://"+host):
                    raise Blocked()
                site=self.headers.get("Sec-Fetch-Site")
                if site not in (None,"none","same-origin"): raise Blocked()
                if self.path not in UI_ROUTES:
                    return self.reply(405,{"error":"post_only"})
                der=self.connection.getpeercert(binary_form=True)
                if not der: raise Blocked()
                with access.lock:
                    access.check(hashlib.sha256(der).digest())
                    name,mime=UI_ROUTES[self.path]
                    data=(ASSETS/name).read_bytes()
                    if len(data)>65536: raise Blocked()
            except Exception: return self.reply(403,{"error":"blocked"})
            self.send_bytes(200,data,mime)
        def do_POST(self):
            try:
                host="127.0.0.1:"+str(self.server.server_port)
                def exact(k,v): return self.headers.get_all(k)==[v]
                if not (exact("Host",host) and exact("Origin","https://"+host)
                    and exact("Sec-Fetch-Site","same-origin") and exact("Content-Type","application/json")):
                    raise Blocked()
                if self.headers.get("Transfer-Encoding") is not None: raise Blocked()
                der=self.connection.getpeercert(binary_form=True)
                if not der: raise Blocked()
                peer=hashlib.sha256(der).digest()
                sizes=self.headers.get_all("Content-Length")
                if not sizes or len(sizes)!=1 or not sizes[0].isdigit(): raise Blocked()
                size=int(sizes[0])
                if not 0<size<=MAX_BODY: raise Blocked()
                b=json.loads(self.rfile.read(size))
                if not isinstance(b,dict): raise Blocked()
                if self.path=="/register/options" and not b: r=access.register_options(peer)
                elif self.path=="/register/finish" and set(b)=={"credential"}: r=access.register_finish(peer,b["credential"])
                elif self.path=="/read/options" and set(b)=={"direction"}: r=access.read_options(peer,b["direction"])
                elif self.path=="/read/finish" and set(b)=={"direction","credential"}: r=access.read_finish(peer,b["direction"],b["credential"])
                else: raise Blocked()
            except Exception: return self.reply(403,{"error":"blocked"})
            self.reply(200,r)
    s=ThreadingHTTPServer(("127.0.0.1",0),Handler)
    try:
        if access.origin is not None: raise ValueError("fixture already bound")
        access.origin="https://127.0.0.1:"+str(s.server_port)
        s.socket=ctx.wrap_socket(s.socket,server_side=True)
    except Exception:
        s.server_close(); raise
    return s
