import json,tempfile,unittest
from datetime import datetime
from pathlib import Path
from v1071.strategy import TW
from v108.m1_runtime import approved_session
from v108.shadow_loop import is_market_session
from v108.standing_authorization import NAME,REVISION

class Standing(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.daily=Path(self.tmp.name)/"m1-v109-opt-in.json"
        self.standing=self.daily.with_name(NAME)
        self.cfg=dict(schema="m1-standing-v1",enabled=True,start_date="2026-12-08",
            end_date="2027-03-07",profile="B",mode="private-alerts",calendar_revision=REVISION,owner_approved=True)
        self.daily.write_text(json.dumps(dict(schema="m1-v109-one-session",enabled=True,profile="B",mode="private-alerts",
            trading_date="2026-12-08",exchange_session_confirmed=True,owner_approved=True)))
    def now(self,day,hour=10,minute=0):
        return datetime.fromisoformat(day).replace(hour=hour,minute=minute,tzinfo=TW)
    def write(self,**changes):
        self.standing.write_text(json.dumps({**self.cfg,**changes}))
    def test_legacy_unchanged_when_absent(self):
        self.assertEqual(approved_session(self.now("2026-12-08"),self.daily),("2026-12-08","B","private-alerts"))
        self.assertIsNone(approved_session(self.now("2026-12-09"),self.daily))
    def test_multiple_days_without_mutation(self):
        self.write()
        original=self.standing.read_bytes()
        for day in ("2026-12-08","2026-12-09","2027-01-04","2027-02-01","2027-02-11","2027-03-05"):
            self.assertEqual(approved_session(self.now(day),self.daily),(day,"B","private-alerts"))
        self.assertEqual(self.standing.read_bytes(),original)
    def test_holidays_expiry_and_session(self):
        self.write()
        for day in ("2026-12-07","2026-12-12","2026-12-25","2027-01-01","2027-02-02","2027-02-03","2027-02-10","2027-03-01","2027-03-08"):
            self.assertIsNone(approved_session(self.now(day),self.daily))
        for day in ("2026-12-25","2027-01-01","2027-02-02","2027-03-01"):
            self.assertFalse(is_market_session(self.now(day)))
        self.assertIsNone(approved_session(self.now("2026-12-08",9,6),self.daily))
        self.assertIsNone(approved_session(self.now("2026-12-08",13,21),self.daily))
    def test_bad_or_disabled_standing_never_revives_daily_m1(self):
        for changes in (dict(enabled=False),dict(owner_approved=False),dict(end_date="2028-01-01"),dict(profile="A"),dict(mode="shadow"),dict(calendar_revision="old")):
            self.write(**changes)
            self.assertIsNone(approved_session(self.now("2026-12-08"),self.daily))
        self.standing.write_text("{broken")
        self.assertIsNone(approved_session(self.now("2026-12-08"),self.daily))
if __name__=="__main__":unittest.main()
