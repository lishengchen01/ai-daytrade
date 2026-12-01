import os
import unittest
from v109.content_rehearsal.lab import Lab,OLD,NEW,identity,security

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
if __name__=="__main__":unittest.main()
