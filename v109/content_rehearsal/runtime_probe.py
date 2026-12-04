"""Bounded fresh-process import and two-heartbeat synthetic rehearsal only."""
import json
import secrets
import subprocess
import sys

from v109.content_rehearsal.lab import OLD, NEW, digest
from v109.content_rehearsal.durable import prepare, session

# The isolated child never imports arbitrary source: it verifies all fixed
# fixture bytes against the parent's expected hashes BEFORE loading alpha.
_CHILD = r"""
import hashlib, importlib.abc, importlib.util, json, os, stat, sys, time
from pathlib import Path
root=Path(sys.argv[1])
req=json.loads(sys.argv[2])
phase=req["phase"]
nonce=req["nonce"]
fault=req["fault"]
if fault=="silent": sys.exit(0)
data={}
hashes={}
for name,expected in req["files"].items():
    p=root/name
    s=p.lstat()
    if (not stat.S_ISREG(s.st_mode) or s.st_nlink!=1 or
        getattr(s,"st_file_attributes",0)&0x400 or
        [s.st_dev,s.st_ino]!=expected["id"]):
        sys.exit(2)
    with p.open("rb") as f:
        s=os.fstat(f.fileno())
        if [s.st_dev,s.st_ino]!=expected["id"]: sys.exit(3)
        raw=f.read(65537)
    if len(raw)>65536: sys.exit(4)
    h=hashlib.sha256(raw).hexdigest()
    if h!=expected["hash"]: sys.exit(5)
    data[name]=raw
    hashes[name]=h
class VerifiedLoader(importlib.abc.Loader):
    def create_module(self,spec): return None
    def exec_module(self,module):
        exec(compile(data["alpha.txt"],"<verified-synthetic-alpha>","exec"),module.__dict__)
spec=importlib.util.spec_from_loader("synthetic_daytrade",VerifiedLoader())
module=importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
if module.status()!=phase or fault=="import_failure": sys.exit(6)
for i in (1,2):
    if i==2: time.sleep(.05)
    response={"nonce":nonce,"pid":os.getpid(),"phase":phase,"seq":i,
              "monotonic_ns":time.monotonic_ns(),"hashes":hashes,
              "version":module.status()}
    if fault=="stale": response["nonce"]="stale"
    if fault=="wrong_phase": response["phase"]="other"
    if fault=="duplicate": response["seq"]=1
    if fault=="one" and i==2: break
    print(json.dumps(response,sort_keys=True),flush=True)
if fault=="nonzero": sys.exit(7)
"""

_FAULTS={"none","silent","import_failure","stale","wrong_phase","duplicate","one","nonzero"}

def probe(lab, phase, fault="none"):
    if phase not in ("original","candidate") or fault not in _FAULTS:
        raise RuntimeError("invalid synthetic probe")
    expected=OLD if phase=="original" else NEW
    lab._verify(expected)
    nonce=secrets.token_hex(32)
    files={k:{"id":list(lab.baseline[k][0]),"hash":digest(v)} for k,v in expected.items()}
    request={"phase":phase,"nonce":nonce,"files":files,"fault":fault}
    try:
        with subprocess.Popen([sys.executable,"-I","-B","-c",_CHILD,str(lab.root),json.dumps(request)],
                              stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,
                              encoding="utf-8",errors="replace") as proc:
            try:
                out,_=proc.communicate(timeout=20)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.communicate()
                raise RuntimeError("runtime probe timeout") from None
            pid=proc.pid
            code=proc.returncode
    except OSError:
        raise RuntimeError("runtime probe launch failed") from None
    if code!=0 or len(out)>16384:
        raise RuntimeError("runtime probe failed")
    try:
        rows=[json.loads(line) for line in out.splitlines()]
        if len(rows)!=2:
            raise ValueError()
        hashes={k:v["hash"] for k,v in files.items()}
        times=[]
        for i,row in enumerate(rows,1):
            if set(row)!={"nonce","pid","phase","seq","monotonic_ns","hashes","version"}:
                raise ValueError()
            if (row["nonce"]!=nonce or type(row["pid"]) is not int or row["pid"]!=pid
                or row["phase"]!=phase or row["version"]!=phase
                or type(row["seq"]) is not int or row["seq"]!=i or row["hashes"]!=hashes
                or type(row["monotonic_ns"]) is not int or row["monotonic_ns"]<=0):
                raise ValueError()
            times.append(row["monotonic_ns"])
        if not times[0]<times[1]:
            raise ValueError()
    except (ValueError,TypeError,KeyError):
        raise RuntimeError("runtime heartbeat mismatch") from None
    lab._verify(expected)
    return phase+"_fresh_import_and_two_heartbeats"

def exercise(root, candidate_fault="none", original_fault="none"):
    # Hold the existing cross-process lock through candidate and original
    # acceptance. The synthetic probe is read-only and exits before rollback.
    with session(root) as lab:
        candidate_ok=False
        try:
            lab.install()
            probe(lab,"candidate",candidate_fault)
            candidate_ok=True
        except Exception:
            pass
        # Restoration must be attempted even when install/import fails.
        lab.recover()
        probe(lab,"original",original_fault)
        return ("candidate_and_original_verified" if candidate_ok
                else "candidate_rejected_original_verified")
