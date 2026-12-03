"""Join the issued-leaf ledger and selection read in the synthetic HTTPS lab.

Only WireIssuanceLab fixtures are accepted. No actual Apple trust, production
hostname, scanner, market data or persistent browser credential is introduced.
"""
from v109.integration_lab.browser_auth_lab import Blocked
from v109.integration_lab.selection_browser_lab import SelectionBrowserLab
from v109.integration_lab.wire_issuance_lab import WireIssuanceLab

class IssuedSelectionLab(SelectionBrowserLab):
    def __init__(self,pin,*,issuer,wall,clock):
        if type(issuer) is not WireIssuanceLab:
            raise ValueError("wire fixture issuer required")
        super().__init__(pin,wall=wall,clock=clock)
        self._issuer=issuer

    def _require_issued(self,peer):
        if not self._issuer.read_allowed(peer):
            self.revoke()
            raise Blocked()

    def approve_fixture(self):
        with self.lock:
            self._require_issued(self.pin)
            super().approve_fixture()

    def check(self,peer):
        super().check(peer)
        self._require_issued(peer)

    def register_finish(self,peer,credential):
        with self.lock:
            result=super().register_finish(peer,credential)
            self.check(peer)
            return result

    def seed_fixture(self,scenario):
        with self.lock:
            self._require_issued(self.pin)
            result=super().seed_fixture(scenario)
            self._require_issued(self.pin)
            return result
