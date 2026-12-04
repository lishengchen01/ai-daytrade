"""Disposable content-only update/recovery experiment, never a production installer."""
import hashlib
import json
import os
import re
import stat
import subprocess
import tempfile
from pathlib import Path

OLD={"alpha.txt":b"VERSION = 'original'\ndef status():\n    return VERSION\n","beta.txt":b"synthetic old beta\n","gamma.txt":b"synthetic old gamma\n"}
NEW={"alpha.txt":b"VERSION = 'candidate'\ndef status():\n    return VERSION\n","beta.txt":b"synthetic new beta\n","gamma.txt":b"synthetic new gamma\n"}
def digest(data): return hashlib.sha256(data).hexdigest()

def identity(path):
    s=path.lstat()
    if not stat.S_ISREG(s.st_mode) or s.st_nlink!=1 or getattr(s,"st_file_attributes",0)&0x400:
        raise RuntimeError("unsafe fixture")
    if not s.st_ino:
        raise RuntimeError("file identity unavailable")
    return (s.st_dev,s.st_ino)

# Only structured error metadata may enter public CI logs, not paths,
# usernames, raw stderr or security descriptor values.
_ACL_COMMAND = r"""
$ErrorActionPreference='Stop'
try {
    # A PowerShell 7 parent can pass an incompatible module search path to
    # Windows PowerShell 5.1. Load the Windows inbox security module by its
    # own installation path, not an inherited or user-controlled module path.
    $module = [System.IO.Path]::Combine($PSHOME, 'Modules\Microsoft.PowerShell.Security\Microsoft.PowerShell.Security.psd1')
    Import-Module -Name $module -ErrorAction Stop
    $acl = Microsoft.PowerShell.Security\Get-Acl -LiteralPath $env:DT_CONTENT_FIXTURE -ErrorAction Stop
    $acl.Sddl
} catch {
    $parts = @($_.Exception.GetType().FullName, [string]$_.CategoryInfo.Category, [string]$_.FullyQualifiedErrorId)
    $safe = foreach ($part in $parts) {
        if ($part -cmatch '^[A-Za-z0-9_.+,]{1,200}$') { $part } else { 'REDACTED' }
    }
    [Console]::Error.WriteLine('DT_ACL_ERROR:' + ($safe -join '|'))
    exit 1
}
"""

def _checked_sddl(result):
    if result.returncode:
        match = re.fullmatch(
            r"DT_ACL_ERROR:([A-Za-z0-9_.+,]{1,200})\|([A-Za-z0-9_.+,]{1,200})\|([A-Za-z0-9_.+,]{1,200})",
            result.stderr.strip())
        detail = "unclassified PowerShell failure"
        if match:
            detail = "type={} category={} error_id={}".format(*match.groups())
        raise RuntimeError(f"Get-Acl failed (exit {result.returncode}): {detail}")
    v=result.stdout.strip()
    if not v.startswith("O:") or "D:" not in v:
        raise RuntimeError("SDDL unavailable")
    return v

def security(path):
    if os.name=="nt":
        ps=Path(os.environ["SystemRoot"])/"System32"/"WindowsPowerShell"/"v1.0"/"powershell.exe"
        env=dict(os.environ,DT_CONTENT_FIXTURE=str(path))
        try:
            r=subprocess.run([str(ps),"-NoProfile","-NonInteractive","-Command",
              _ACL_COMMAND], env=env,capture_output=True,text=True,
              errors="replace",timeout=15,check=False)
        except subprocess.TimeoutExpired:
            raise RuntimeError("Get-Acl timed out") from None
        except OSError as exc:
            raise RuntimeError(f"Get-Acl process launch failed (errno={exc.errno})") from None
        return _checked_sddl(r)
    return path.stat().st_mode # POSIX regression only, not Windows ACL proof

class Lab:
    def __init__(self):
        self._temp=tempfile.TemporaryDirectory(prefix="daytrade-content-lab-")
        self.root=Path(self._temp.name).resolve()
        self.baseline={}
        for name,data in OLD.items():
            p=self.root/name;p.write_bytes(data)
            self.baseline[name]=(identity(p),security(p))
        self.journal=self.root/"intent.json"
    def close(self): self._temp.cleanup()
    def _path(self,name):
        if name not in OLD:raise RuntimeError("unknown fixture")
        p=self.root/name
        if (identity(p),security(p))!=self.baseline[name]:
            raise RuntimeError("fixture identity or security changed")
        return p
    def _verify(self,values):
        for name,value in values.items():
            if self._path(name).read_bytes()!=value:
                raise RuntimeError("content mismatch")
    def _intent(self):
        # New file only; never replace the existing fixture. Crash durability of
        # the directory entry is not established by this demonstration.
        with self.journal.open("xb") as f:
            f.write(json.dumps({k:digest(v) for k,v in OLD.items()}).encode())
            f.flush();os.fsync(f.fileno())
    def _write(self,name,data,partial=False):
        p=self._path(name)
        with p.open("r+b") as f:
            s=os.fstat(f.fileno())
            if (s.st_dev,s.st_ino)!=self.baseline[name][0]:
                raise RuntimeError("opened different fixture")
            f.seek(0)
            if partial:
                # The first half can equal the original prefix. Ensure the
                # synthetic fault actually changes bytes without completing
                # the candidate, rather than simulating a no-op crash.
                original=OLD[name]
                first=next((i for i,(a,b) in enumerate(zip(original,data)) if a!=b),None)
                if first is None:
                    raise RuntimeError("no differing synthetic prefix")
                cut=max(1,len(data)//2,first+1)
                if cut>=len(data):
                    raise RuntimeError("no partial synthetic prefix")
                mixed=data[:cut]+original[cut:]
                if mixed in (original,data):
                    # Same suffix could make a prefix write complete the
                    # update. Use a bounded synthetic torn byte instead.
                    f.seek(first)
                    f.write(bytes([data[first]^0xff]))
                else:
                    f.write(data[:cut])
            else:
                f.write(data)
                f.truncate()
            f.flush();os.fsync(f.fileno())
        self._path(name)
        if partial:raise RuntimeError("injected partial write")
    def install(self,fail_at=None):
        self._verify(OLD)
        self._intent()
        try:
            for index,(name,data) in enumerate(NEW.items()):
                self._write(name,data,partial=index==fail_at)
            self._verify(NEW)
            return "candidate_content_verified"
        except Exception:
            self.recover()
            return "original_content_restored"
    def recover(self):
        expected={k:digest(v) for k,v in OLD.items()}
        if json.loads(self.journal.read_text())!=expected:
            raise RuntimeError("invalid intent")
        errors=[]
        for name,data in OLD.items():
            try:self._write(name,data)
            except Exception:errors.append(name)
        if errors:raise RuntimeError("recovery incomplete")
        self._verify(OLD)
        return "original_content_restored"
