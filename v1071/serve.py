"""Private localhost push service with optional separate volatile relay."""
from pathlib import Path
from waitress import serve
from .push_service import create_app

if __name__ == "__main__":
    from v108.live_handoff import bridge_token, start_loopback
    from v108.local_dispatch import _config, owner_device_matches
    root = Path.home() / ".ai-daytrade-private"
    token = bridge_token(root)
    store = close = None

    def binding():
        if not token or bridge_token(root) != token:
            return None
        cfg = _config(root / "v1082-private-notify.json")
        if cfg and owner_device_matches(root, cfg["device_sha256"]):
            return cfg["device_sha256"]
        return None

    if token and binding():
        try:
            store, close, _ = start_loopback(root, token, binding)
        except OSError:
            print("Private volatile relay unavailable; existing push remains active.")
    try:
        serve(create_app(store), host="127.0.0.1", port=8787, threads=4)
    finally:
        if close:
            close()
