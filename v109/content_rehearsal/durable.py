"""Synthetic, parent-owned temporary content recovery lab. NOT an installer.

Only the three fixed fixtures are supported. No production path or ACL edits.
Process-crash rehearsal, not power-loss durability or hostile-directory safety.
"""
import contextlib
import json
import os
import stat
import tempfile
from pathlib import Path

from v109.content_rehearsal.lab import Lab, OLD, NEW, digest, identity, security

PREFIX = "daytrade-durable-lab-"
JOURNAL = "intent.json"
LOCK = "transaction.lock"

def _root(root):
    p = Path(root)
    if not p.is_absolute() or p.resolve() != p or p.parent != Path(tempfile.gettempdir()).resolve():
        raise RuntimeError("not an isolated temp root")
    s = p.lstat()
    if not p.name.startswith(PREFIX) or not stat.S_ISDIR(s.st_mode) or getattr(s,"st_file_attributes",0)&0x400:
        raise RuntimeError("not an isolated temp root")
    return p

def _sync_dir(root):
    if os.name != "nt":
        fd = os.open(root, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

def _new_file(path, data):
    with path.open("xb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())

@contextlib.contextmanager
def prepare():
    # Parent owns lifetime. A crashing child cannot delete this directory.
    with tempfile.TemporaryDirectory(prefix=PREFIX) as name:
        root = _root(Path(name).resolve())
        baseline = {}
        for key, data in OLD.items():
            p = root/key
            _new_file(p, data)
            baseline[key] = [list(identity(p)), security(p)]
        lock = root/LOCK
        _new_file(lock, b"L")
        payload = {
            "schema": 1,
            "baseline": baseline,
            "lock_identity": list(identity(lock)),
            "old": {k:digest(v) for k,v in OLD.items()},
            "new": {k:digest(v) for k,v in NEW.items()},
        }
        _new_file(root/JOURNAL, json.dumps(payload, sort_keys=True).encode("ascii"))
        _sync_dir(root)
        yield root

def _fd_identity(f):
    s = os.fstat(f.fileno())
    return (s.st_dev,s.st_ino)

def _valid_id(value):
    return isinstance(value,list) and len(value)==2 and all(type(n) is int and n>=0 for n in value) and value[1]>0

def _manifest(root):
    p = root/JOURNAL
    before = identity(p)
    with p.open("rb") as f:
        if _fd_identity(f)!=before:
            raise RuntimeError("journal identity changed")
        raw = f.read(65537)
    if len(raw)>65536 or identity(p)!=before:
        raise RuntimeError("invalid journal")
    try:
        j=json.loads(raw)
        if set(j)!={"schema","baseline","lock_identity","old","new"} or type(j["schema"]) is not int or j["schema"]!=1:
            raise ValueError()
        if j["old"]!={k:digest(v) for k,v in OLD.items()} or j["new"]!={k:digest(v) for k,v in NEW.items()}:
            raise ValueError()
        if not _valid_id(j["lock_identity"]) or set(j["baseline"])!=set(OLD):
            raise ValueError()
        baseline={}
        for name, row in j["baseline"].items():
            if not isinstance(row,list) or len(row)!=2 or not _valid_id(row[0]):
                raise ValueError()
            acl=row[1]
            if os.name=="nt":
                if not isinstance(acl,str) or not acl.startswith("O:") or "D:" not in acl:
                    raise ValueError()
            elif type(acl) is not int:
                raise ValueError()
            baseline[name]=(tuple(row[0]),acl)
        return baseline,tuple(j["lock_identity"])
    except (ValueError,TypeError,KeyError):
        raise RuntimeError("invalid journal") from None

@contextlib.contextmanager
def _locked(root):
    p=root/LOCK
    before=identity(p)
    with p.open("r+b") as f:
        if _fd_identity(f)!=before:
            raise RuntimeError("invalid lock fixture")
        f.seek(0)
        try:
            if os.name=="nt":
                import msvcrt
                msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(f.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError:
            raise RuntimeError("lab lock unavailable") from None
        try:
            if identity(p)!=before or f.read(2)!=b"L":
                raise RuntimeError("lock identity or fixture changed")
            yield before
        finally:
            f.seek(0)
            if os.name=="nt":
                msvcrt.locking(f.fileno(),msvcrt.LK_UNLCK,1)
            else:
                fcntl.flock(f.fileno(),fcntl.LOCK_UN)

class _Session(Lab):
    # Reuse previously CI-verified exact security/identity and r+b/fsync methods.
    # No TemporaryDirectory ownership, no old in-memory-only intent path.
    def __init__(self,root,baseline):
        self.root=root
        self.baseline=baseline
        self.active=True

    def _path(self,name):
        if not self.active:
            raise RuntimeError("lab session closed")
        return super()._path(name)

    def close(self):
        self.active=False

    def install(self,crash_at=None):
        if crash_at not in (None,0,1,2):
            raise RuntimeError("invalid synthetic crash point")
        self._verify(OLD)
        for index,(name,data) in enumerate(NEW.items()):
            if index==crash_at:
                try:
                    self._write(name,data,partial=True)
                except RuntimeError as exc:
                    if str(exc)!="injected partial write":
                        raise
                    os._exit(73)  # real child-process exit after fsync
                raise RuntimeError("expected partial write")
            self._write(name,data)
        self._verify(NEW)
        return "candidate_content_verified"

    def recover(self):
        # Always roll back; no production commit or release authorization.
        errors=[]
        for name,data in OLD.items():
            try:
                self._write(name,data)
            except Exception:
                errors.append(name)
        if errors:
            raise RuntimeError("recovery incomplete")
        self._verify(OLD)
        return "original_content_restored"

@contextlib.contextmanager
def session(root):
    root=_root(root)
    with _locked(root) as lock_id:
        baseline,expected_lock=_manifest(root)
        if lock_id!=expected_lock:
            raise RuntimeError("lock baseline changed")
        x=_Session(root,baseline)
        try:
            yield x
        finally:
            x.close()
