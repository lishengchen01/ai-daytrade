"""CI-only patch rehearsal of the pinned upstream ACME verification boundary.

Never run against an installed daemon or production CA. The upstream module
source is copied to a new runner temp directory, not modified in place.
The Go package helper and daemon use the same mandatory nonce check.
"""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

MODULE="github.com/smallstep/certificates@v0.30.2"
BLOB="f328a25efdf4e85b4d6840c9b69396eb090c8b1a"
OLD='''		if len(data.Nonce) != 0 {
			sum := sha256.Sum256([]byte(ch.Token))
			if subtle.ConstantTimeCompare(data.Nonce, sum[:]) != 1 {
				return storeError(ctx, db, ch, true, NewDetailedError(ErrorBadAttestationStatementType, "challenge token does not match"))
			}
		}'''
NEW='''		if !daytradeAppleNonceMatches(data.Nonce, ch.Token) {
			return storeError(ctx, db, ch, true, NewDetailedError(ErrorBadAttestationStatementType, "challenge token does not match"))
		}'''
HELPER='''package acme

import (
    "crypto/sha256"
    "crypto/subtle"
)

// Daytrade candidate: absent or malformed freshness proof is never accepted.
func daytradeAppleNonceMatches(nonce []byte, token string) bool {
    if len(nonce) != sha256.Size || token == "" {
        return false
    }
    sum := sha256.Sum256([]byte(token))
    return subtle.ConstantTimeCompare(nonce, sum[:]) == 1
}
'''
TEST='''package acme

import (
    "crypto/sha256"
    "testing"
)

func TestDaytradeMandatoryAppleNonce(t *testing.T) {
    token := "fixture-challenge"
    good := sha256.Sum256([]byte(token))
    old := sha256.Sum256([]byte("old-fixture-challenge"))
    empty := sha256.Sum256(nil)
    for _, c := range []struct{name string; nonce []byte; token string; want bool}{
        {"matching", good[:], token, true},
        {"missing", nil, token, false},
        {"empty", []byte{}, token, false},
        {"short", good[:31], token, false},
        {"oversized", append(append([]byte{},good[:]...),0), token, false},
        {"replay", old[:], token, false},
        {"empty token", empty[:], "", false},
    } {
        t.Run(c.name,func(t *testing.T){
            if daytradeAppleNonceMatches(c.nonce,c.token)!=c.want {
                t.Fatal("unexpected freshness decision")
            }
        })
    }
}
'''

def main():
    if os.environ.get("GITHUB_ACTIONS")!="true":
        raise RuntimeError("isolated CI only")
    base=Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    meta=json.loads(subprocess.check_output(["go","mod","download","-json",MODULE],text=True))
    if meta.get("Path")!="github.com/smallstep/certificates" or meta.get("Version")!="v0.30.2" or not meta.get("Sum","").startswith("h1:"):
        raise RuntimeError("unexpected upstream module")
    with tempfile.TemporaryDirectory(prefix="daytrade-strict-ca-",dir=base) as td:
        src=Path(td)/"upstream"
        shutil.copytree(meta["Dir"],src)
        for root,dirs,files in os.walk(src):
            os.chmod(root,0o700)
        target=src/"acme"/"challenge.go"
        raw=target.read_bytes()
        blob=hashlib.sha1(b"blob "+str(len(raw)).encode()+b"\0"+raw).hexdigest()
        if blob!=BLOB:
            raise RuntimeError("upstream source pin mismatch")
        s=raw.decode("utf-8")
        if s.count(OLD)!=1:
            raise RuntimeError("unexpected validation boundary")
        target.chmod(0o600)
        target.write_text(s.replace(OLD,NEW),encoding="utf-8")
        for name,body in (("daytrade_nonce.go",HELPER),("daytrade_nonce_test.go",TEST)):
            with (src/"acme"/name).open("x",encoding="utf-8") as fp:fp.write(body)
        subprocess.run(["go","test","./acme","-run","^TestDaytradeMandatoryAppleNonce$","-count=1","-v"],cwd=src,check=True)
        exe=Path(td)/"step-ca"
        subprocess.run(["go","build","-o",str(exe),"./cmd/step-ca"],cwd=src,check=True)
        subprocess.run([os.sys.executable,"-m","unittest","v109.integration_lab.test_real_ca_order","-v"],
            env={**os.environ,"DAYTRADE_STEP_CA":str(exe)},check=True)

if __name__=="__main__":main()
