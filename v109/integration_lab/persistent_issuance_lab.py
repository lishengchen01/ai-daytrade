"""Persistent synthetic issuance ledger; not a real CA or production store.

Only caller-owned temporary fixtures. Restart denies automatic activation;
explicit local revoke is required to clear an interrupted transaction.
No keys, raw device IDs, certificate bytes or credentials in SQLite.
"""
import contextlib
import hashlib
import sqlite3
import stat
import tempfile
from pathlib import Path
from cryptography import x509
from cryptography.hazmat.primitives import hashes
from v109.integration_lab.issuance_lab import IssuanceLab
from v109.integration_lab.browser_auth_lab import BrowserLab,Blocked

PREFIX="daytrade-issuance-ledger-"
LIMIT=256

def _path(path,existing=True):
    p=Path(path)
    if (not p.is_absolute() or p.resolve()!=p or p.name!="ledger.sqlite3"
        or not p.parent.name.startswith(PREFIX)
        or p.parent.parent!=Path(tempfile.gettempdir()).resolve()):
        raise RuntimeError("isolated fixture ledger required")
    s=p.parent.lstat()
    if not stat.S_ISDIR(s.st_mode) or getattr(s,"st_file_attributes",0)&0x400:
        raise RuntimeError("unsafe fixture directory")
    if existing:
        s=p.lstat()
        if not stat.S_ISREG(s.st_mode) or s.st_nlink!=1 or getattr(s,"st_file_attributes",0)&0x400:
            raise RuntimeError("unsafe fixture ledger")
    return p

def create_fixture_ledger(path):
    p=_path(path,False)
    with p.open("xb"): pass
    with contextlib.closing(sqlite3.connect(p.as_uri()+"?mode=rw",uri=True)) as db:
        db.execute("PRAGMA journal_mode=DELETE")
        db.execute("PRAGMA synchronous=FULL")
        db.executescript("""
          CREATE TABLE state(id INTEGER PRIMARY KEY CHECK(id=1),
             epoch INTEGER NOT NULL CHECK(epoch>=0),
             phase TEXT NOT NULL CHECK(phase IN ('idle','approved','pending','active')),
             leaf BLOB);
          INSERT INTO state VALUES(1,0,'idle',NULL);
          CREATE TABLE used(kind TEXT NOT NULL, digest BLOB NOT NULL,
             PRIMARY KEY(kind,digest));
        """)
        db.commit()

class PersistentIssuanceLab(IssuanceLab):
    def __init__(self,path,**kwargs):
        super().__init__(**kwargs)
        self._dbpath=_path(path)
        self._lease=None
        with self._transaction() as db:
            self._state(db)

    @contextlib.contextmanager
    def _transaction(self):
        p=_path(self._dbpath)
        with contextlib.closing(sqlite3.connect(p.as_uri()+"?mode=rw",uri=True,timeout=2,isolation_level=None)) as db:
            db.execute("PRAGMA synchronous=FULL")
            db.execute("BEGIN IMMEDIATE")
            try:
                yield db
                db.execute("COMMIT")
            except BaseException:
                if db.in_transaction: db.execute("ROLLBACK")
                raise

    def _state(self,db):
        rows=db.execute("SELECT id,epoch,phase,leaf FROM state").fetchall()
        if len(rows)!=1: raise RuntimeError("invalid ledger state")
        i,e,p,l=rows[0]
        if (i!=1 or type(e) is not int or e<0 or p not in ("idle","approved","pending","active")
            or (p=="active" and (not isinstance(l,bytes) or len(l)!=32))
            or (p!="active" and l is not None)):
            raise RuntimeError("invalid ledger state")
        return e,p,l

    def _transition(self,db,epoch,phase,leaf=None):
        if db.execute("UPDATE state SET epoch=?,phase=?,leaf=? WHERE id=1",(epoch,phase,leaf)).rowcount!=1:
            raise RuntimeError("ledger transition failed")

    def _mark(self,db,kind,value):
        if not isinstance(value,bytes) or len(value)!=32:
            raise RuntimeError("invalid digest")
        if db.execute("SELECT COUNT(*) FROM used").fetchone()[0]>=LIMIT:
            raise RuntimeError("fixture ledger limit")
        db.execute("INSERT INTO used VALUES(?,?)",(kind,value))

    def _drop_local(self):
        # Do not implicitly revoke a different process's active lease on close.
        super().revoke()
        self._lease=None

    def approve_fixture(self):
        with self._lock:
            try:
                with self._transaction() as db:
                    e,p,_=self._state(db)
                    if self._closed or p!="idle" or self._lease is not None:
                        raise RuntimeError("approval unavailable")
                    super().approve_fixture()
                    self._transition(db,e,"approved")
                self._lease=e
            except Exception:
                self._drop_local()
                raise RuntimeError("durable approval blocked") from None

    def authorize_csr(self,body,**kwargs):
        with self._lock:
            try:
                with self._transaction() as db:
                    e,p,_=self._state(db)
                    if self._lease!=e or p!="approved": return {"allow":False}
                    result=super().authorize_csr(body,**kwargs)
                    if not result["allow"]: return result
                    # Persist accepted request AND key before returning allow.
                    self._mark(db,"request",hashlib.sha256(body).digest())
                    self._mark(db,"key",self._pending[2])
                    self._transition(db,e,"pending")
                return {"allow":True}
            except Exception:
                self._drop_local()
                return {"allow":False}

    def activate_fixture(self,cert_der,**kwargs):
        with self._lock:
            try:
                with self._transaction() as db:
                    e,p,_=self._state(db)
                    if self._lease!=e or p!="pending": return False
                    if not super().activate_fixture(cert_der,**kwargs): return False
                    pin=self._active[1]
                    self._mark(db,"leaf",pin)
                    self._transition(db,e,"active",pin)
                return True
            except Exception:
                self._drop_local()
                return False

    def read_allowed(self,verified_tls_leaf_pin):
        with self._lock:
            try:
                with self._transaction() as db:
                    e,p,l=self._state(db)
                    return (self._lease==e and p=="active" and l==verified_tls_leaf_pin
                            and super().read_allowed(verified_tls_leaf_pin))
            except Exception:
                self._drop_local()
                return False

    def revoke(self):
        # Trusted local management operation, not exposed to the browser.
        with self._lock:
            self._drop_local()
            with self._transaction() as db:
                e,_,_=self._state(db)
                self._transition(db,e+1,"idle")
            # Digests remain as permanent tombstones for this fixture ledger.

    def close(self):
        with self._lock:
            self._drop_local()
            self._closed=True

class LedgerBrowserLab(BrowserLab):
    """Same synthetic WebAuthn protocol; independently enforce live ledger."""
    def __init__(self,pin,*,issuer,**kwargs):
        if not isinstance(issuer,PersistentIssuanceLab):
            raise ValueError("fixture issuer required")
        super().__init__(pin,**kwargs)
        self._issuer=issuer

    def check(self,peer):
        super().check(peer)
        if not self._issuer.read_allowed(peer):
            self.revoke()
            raise Blocked()

    def register_finish(self,peer,credential):
        with self.lock:
            result=super().register_finish(peer,credential)
            self.check(peer)
            return result

    def read_finish(self,peer,direction,credential):
        with self.lock:
            result=super().read_finish(peer,direction,credential)
            self.check(peer)
            return result
