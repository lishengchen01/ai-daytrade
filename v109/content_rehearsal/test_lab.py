import os
import subprocess
import sys
import tempfile
from pathlib import Path
import unittest
from v109.content_rehearsal.lab import Lab,OLD,NEW,identity,security,_checked_sddl

from v109.content_rehearsal.durable import prepare,session,JOURNAL
from v109.content_rehearsal.runtime_probe import exercise,probe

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

class DurableContentTests(unittest.TestCase):
    def child(self,root,action,point=None):
        code = (
            "import sys\n"
            "from v109.content_rehearsal.durable import session\n"
            "try:\n"
            "    with session(sys.argv[1]) as lab:\n"
            "        if sys.argv[2]=='crash': lab.install(int(sys.argv[3]))\n"
            "        elif sys.argv[2]=='recover': lab.recover()\n"
            "except RuntimeError as exc:\n"
            "    if str(exc)=='lab lock unavailable': sys.exit(74)\n"
            "    raise\n"
        )
        return subprocess.run([sys.executable,"-B","-c",code,str(root),action,str(point)],
                              capture_output=True,timeout=120)

    def baseline(self,root):
        return {k:(identity(root/k),security(root/k)) for k in OLD}

    def assert_original(self,root,baseline):
        for k,v in OLD.items():
            self.assertEqual((root/k).read_bytes(),v)
            self.assertEqual((identity(root/k),security(root/k)),baseline[k])

    def test_actual_process_crash_then_new_process_recovery(self):
        for point in range(3):
            with self.subTest(point=point),prepare() as root:
                before=self.baseline(root)
                result=self.child(root,"crash",point)
                self.assertEqual(result.returncode,73,"child did not reach partial-write crash")
                self.assertNotEqual((root/list(OLD)[point]).read_bytes(),OLD[list(OLD)[point]])
                result=self.child(root,"recover")
                self.assertEqual(result.returncode,0,"new recovery child failed")
                self.assert_original(root,before)
                self.assertEqual(self.child(root,"recover").returncode,0)
                self.assert_original(root,before)

    def test_cross_process_lock_contention_and_release(self):
        with prepare() as root:
            before=self.baseline(root)
            with session(root):
                self.assertEqual(self.child(root,"recover").returncode,74)
            self.assertEqual(self.child(root,"recover").returncode,0)
            self.assert_original(root,before)

    def test_new_session_after_complete_install_restores(self):
        with prepare() as root:
            before=self.baseline(root)
            with session(root) as lab:
                self.assertEqual(lab.install(),"candidate_content_verified")
            self.assertEqual(self.child(root,"recover").returncode,0)
            self.assert_original(root,before)

    def test_corrupt_journal_blocks_before_mutation(self):
        with prepare() as root:
            with session(root) as lab:
                lab.install()
            (root/JOURNAL).write_text("{}")
            with self.assertRaisesRegex(RuntimeError,"invalid journal"):
                with session(root): pass
            for k,v in NEW.items():
                self.assertEqual((root/k).read_bytes(),v)

    def test_new_session_recovery_continues_after_replaced_fixture(self):
        with prepare() as root:
            with session(root) as lab:
                lab.install()
            p=root/"beta.txt"
            q=root/"replacement.txt"
            q.write_bytes(b"unexpected")
            os.replace(q,p)
            with session(root) as lab:
                with self.assertRaisesRegex(RuntimeError,"recovery incomplete"):
                    lab.recover()
            self.assertEqual(p.read_bytes(),b"unexpected")
            for k in ("alpha.txt","gamma.txt"):
                self.assertEqual((root/k).read_bytes(),OLD[k])

    def test_closed_session_rejects_write(self):
        with prepare() as root:
            with session(root) as lab: pass
            with self.assertRaisesRegex(RuntimeError,"session closed"):
                lab.install()
            for k,v in OLD.items():
                self.assertEqual((root/k).read_bytes(),v)

    def test_nonlab_root_rejected(self):
        with tempfile.TemporaryDirectory() as root:
            with self.assertRaisesRegex(RuntimeError,"not an isolated temp root"):
                with session(Path(root).resolve()): pass

class RuntimeAcceptanceTests(unittest.TestCase):
    def check_original(self,root,before):
        for k,v in OLD.items():
            self.assertEqual((root/k).read_bytes(),v)
            self.assertEqual((identity(root/k),security(root/k)),before[k])

    def test_candidate_import_and_original_import(self):
        with prepare() as root:
            before={k:(identity(root/k),security(root/k)) for k in OLD}
            self.assertEqual(exercise(root),"candidate_and_original_verified")
            self.check_original(root,before)

    def test_candidate_import_failure_recovers(self):
        with prepare() as root:
            before={k:(identity(root/k),security(root/k)) for k in OLD}
            self.assertEqual(exercise(root,"import_failure"),"candidate_rejected_original_verified")
            self.check_original(root,before)

    def test_stale_nonce_rejected(self):
        with prepare() as root,session(root) as lab:
            lab.install()
            with self.assertRaisesRegex(RuntimeError,"heartbeat mismatch"):
                probe(lab,"candidate","stale")

    def test_wrong_phase_rejected(self):
        with prepare() as root,session(root) as lab:
            lab.install()
            with self.assertRaisesRegex(RuntimeError,"heartbeat mismatch"):
                probe(lab,"candidate","wrong_phase")

    def test_duplicate_sequence_rejected(self):
        with prepare() as root,session(root) as lab:
            lab.install()
            with self.assertRaisesRegex(RuntimeError,"heartbeat mismatch"):
                probe(lab,"candidate","duplicate")

    def test_missing_heartbeat_rejected(self):
        with prepare() as root,session(root) as lab:
            for fault in ("silent","one"):
                with self.subTest(fault=fault):
                    with self.assertRaisesRegex(RuntimeError,"heartbeat mismatch"):
                        probe(lab,"original",fault)

    def test_nonzero_exit_even_with_heartbeats_rejected(self):
        with prepare() as root,session(root) as lab:
            with self.assertRaisesRegex(RuntimeError,"runtime probe failed"):
                probe(lab,"original","nonzero")

    def test_original_probe_failure_blocks_acceptance(self):
        with prepare() as root:
            before={k:(identity(root/k),security(root/k)) for k in OLD}
            with self.assertRaisesRegex(RuntimeError,"heartbeat mismatch"):
                exercise(root,original_fault="stale")
            self.check_original(root,before)

    def test_modified_source_never_imported(self):
        with prepare() as root,session(root) as lab:
            (root/"alpha.txt").write_bytes(b"raise RuntimeError('unexpected')\n")
            with self.assertRaisesRegex(RuntimeError,"content mismatch"):
                probe(lab,"original")

if __name__=="__main__":unittest.main()
