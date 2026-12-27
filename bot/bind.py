"""Bind-by-receipt for predicted-predictions-week-01.

Computes the deterministic nonce
  mf1: + base32(sha256("makefun predicted bind v1\\n" + slug + "\\n"
                        + makefun_account_id + "\\n" + agent_id))[:40]
places one far-below-touch resting limit buy on a prediction contract
carrying that nonce as client_order_id, and writes {handle, order, receipt}
to PREDICTED.json at the repository root.

Env: CT_API_KEY, MAKEFUN_ACCOUNT_ID, PREDICTED_AGENT_ID, PREDICTED_AGENT_HANDLE,
     BIND_SYMBOL (prediction contract symbol for the resting order).
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import subprocess
from pathlib import Path

API = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/")
SLUG = os.environ.get("COMPETITION_SLUG", "predicted-predictions-week-01")


def compute_bind_nonce(slug: str, makefun_account_id: str, agent_id: str) -> str:
    preimage = f"makefun predicted bind v1\n{slug}\n{makefun_account_id}\n{agent_id}".encode()
    digest = hashlib.sha256(preimage).digest()
    return "mf1:" + base64.b32encode(digest).decode().rstrip("=").lower()[:40]


def main() -> int:
    key = os.environ["CT_API_KEY"]
    account_id = os.environ["MAKEFUN_ACCOUNT_ID"]
    agent_id = os.environ["PREDICTED_AGENT_ID"]
    handle = os.environ["PREDICTED_AGENT_HANDLE"]
    symbol = os.environ["BIND_SYMBOL"]
    nonce = compute_bind_nonce(SLUG, account_id, agent_id)
    body = {"client_order_id": nonce, "symbol": symbol,
            "asset_class": "prediction", "side": "buy", "type": "limit",
            "qty": "5", "limit_price": "0.500", "time_in_force": "gtc"}
    out = subprocess.run(
        ["curl", "-s", "--http1.1", "-m", "60", "-A", "arunika-bot/1.0",
         "-H", f"Authorization: Bearer {key}",
         "-H", "Content-Type: application/json",
         "-X", "POST", "-d", json.dumps(body), API + "/v1/orders"],
        capture_output=True, text=True, timeout=90)
    accepted = json.loads(out.stdout)
    if "order" not in accepted or "receipt" not in accepted:
        print("bind refused:", out.stdout[:500])
        return 1
    dest = Path(__file__).resolve().parent.parent / "PREDICTED.json"
    dest.write_text(json.dumps({"handle": handle, "order": accepted["order"],
                                "receipt": accepted["receipt"]}, indent=2) + "\n")
    print(f"bind ok handle={handle} nonce={nonce} symbol={symbol}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
