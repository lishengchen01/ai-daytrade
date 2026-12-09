import json,tempfile,unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch
from v108 import manage_standing as cli
from v1071.strategy import TW

class ManageStanding(unittest.TestCase):
    def test_explicit_approval_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(cli,"ROOT",Path(tmp)), patch.object(cli,"verify_local_readiness"), patch.object(cli,"status",return_value={"enabled":True}), patch.object(cli,"datetime") as clock, patch("sys.argv",["manage_standing","enable"]):
            clock.now.return_value=datetime(2026,12,8,16,tzinfo=TW)
            dest=Path(tmp)/cli.NAME
            with patch("builtins.input",return_value="NO"):self.assertEqual(cli.main(),1)
            self.assertFalse(dest.exists())
            with patch("builtins.input",return_value="ENABLE"):self.assertEqual(cli.main(),0)
            old=dest.read_bytes()
            self.assertEqual(json.loads(old)["end_date"],"2027-03-07")
            with patch("builtins.input",return_value="ENABLE"):self.assertEqual(cli.main(),1)
            self.assertEqual(dest.read_bytes(),old)
            with patch("sys.argv",["manage_standing","disable"]):self.assertEqual(cli.main(),0)
            self.assertFalse(json.loads(dest.read_bytes())["enabled"])
    def test_disabled_private_push_cannot_create_grant(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(cli,"ROOT",Path(tmp)), patch.object(cli,"verify_local_readiness"), patch.object(cli,"status",return_value={"enabled":False}),patch.object(cli,"datetime") as clock,patch("sys.argv",["manage_standing","enable"]):
            clock.now.return_value=datetime(2026,12,8,16,tzinfo=TW)
            self.assertEqual(cli.main(),1)
            self.assertFalse((Path(tmp)/cli.NAME).exists())

if __name__=="__main__":unittest.main()
