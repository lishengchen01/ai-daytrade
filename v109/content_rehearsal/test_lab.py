import os
import subprocess
import unittest
from v109.content_rehearsal.lab import Lab,OLD,NEW,identity,security,_checked_sddl

class ContentTests(unittest.TestCase):
    def lab(self):
        x=Lab();self.addCleanup(x.close);return x
    def unchanged(self,x,values):
        for k,v in values.items():
            p=x.root/k
            self.assertEqual(p.read_bytes(),v)
            self.assertEqual((identity(p),security(p)),x.baseline[k])
    def test_install_and_restore(self):
        x=self.lab()
        self.assertEqual(x.install(),"candidate_content_verified")
        self.unchanged(x,NEW)
        self.assertEqual(x.recover(),"original_content_restored")
        self.unchanged(x,OLD)
    def test_partial_first(self):
        x=self.lab();self.assertEqual(x.install(0),"original_content_restored");self.unchanged(x,OLD)
    def test_partial_second(self):
        x=self.lab();self.assertEqual(x.install(1),"original_content_restored");self.unchanged(x,OLD)
    def test_partial_third(self):
        x=self.lab();self.assertEqual(x.install(2),"original_content_restored");self.unchanged(x,OLD)
    def test_repeat_recovery(self):
        x=self.lab();x.install();x.recover();x.recover();self.unchanged(x,OLD)
    def test_corrupt_intent_blocks(self):
        x=self.lab();x.install();x.journal.write_text("{}")
        with self.assertRaises(RuntimeError):x.recover()
        self.unchanged(x,NEW)
    def test_replaced_file_blocks(self):
        x=self.lab();p=x.root/"beta.txt";q=x.root/"replacement.txt"
        q.write_bytes(OLD["beta.txt"]);os.replace(q,p)
        with self.assertRaises(RuntimeError):x.install()
        self.assertEqual(p.read_bytes(),OLD["beta.txt"])
    def test_recovery_attempts_other_files(self):
        x=self.lab();x.install()
        p=x.root/"beta.txt";q=x.root/"replacement.txt";q.write_bytes(b"unexpected");os.replace(q,p)
        with self.assertRaises(RuntimeError):x.recover()
        for k in ("alpha.txt","gamma.txt"):self.assertEqual((x.root/k).read_bytes(),OLD[k])
        self.assertEqual(p.read_bytes(),b"unexpected")
class AclDiagnosticTests(unittest.TestCase):
    def test_structured_error_retained(self):
        r=subprocess.CompletedProcess([],1,"","DT_ACL_ERROR:System.UnauthorizedAccessException|PermissionDenied|GetAclError,Microsoft.PowerShell.Commands.GetAclCommand\n")
        with self.assertRaisesRegex(RuntimeError,"PermissionDenied"):
            _checked_sddl(r)
    def test_unstructured_stderr_redacted(self):
        r=subprocess.CompletedProcess([],1,"","private-path-or-data")
        with self.assertRaises(RuntimeError) as ctx:
            _checked_sddl(r)
        self.assertIn("unclassified",str(ctx.exception))
        self.assertNotIn("private-path-or-data",str(ctx.exception))
    def test_failure_never_accepts_sddl(self):
        r=subprocess.CompletedProcess([],1,"O:SYG:SYD:(A;;FA;;;SY)","")
        with self.assertRaises(RuntimeError):
            _checked_sddl(r)
    def test_success_preserves_exact_sddl(self):
        value="O:SYG:SYD:AI(A;;FA;;;SY)"
        self.assertEqual(_checked_sddl(subprocess.CompletedProcess([],0,value+"\n","")),value)
    def test_missing_sddl_blocks(self):
        with self.assertRaises(RuntimeError):
            _checked_sddl(subprocess.CompletedProcess([],0,"",""))

if __name__=="__main__":unittest.main()
