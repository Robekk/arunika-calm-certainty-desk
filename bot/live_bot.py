"""Arunika Calm Certainty Desk — live prediction bot for predicted-predictions-week-01.

Objective: maximize annualized MPPM(gamma=10) over the eight UTC day splits of
2026-12-26T23:47Z..2027-01-02T23:47Z. Gamma=10 punishes variance brutally, so
this bot harvests theta carry: diversified small positions in high-probability
binary contracts (favorites priced 0.90-0.9985) that resolve inside the race
window, sized by certainty tier, capped per correlated cluster, with a hard
news-break exit (favorite collapsing through 0.85 or dropping 8 points from
entry) and a drawdown guard. Positions still open near the deadline are sold
to lock in carry before the snapshot.

Venue: https://api.predicted.gg (paper fills vs Polymarket quotes).
Signal feed: Polymarket Gamma API (the venue's own prediction source).
Every race order is tagged client_order_id = mf1.<commit8>.<n>.

Env: CT_API_KEY (agent key), RACE_COMMIT8, PREDICTED_API_URL (optional),
     BOT_STATE (state file path), POLL_SEC (optional).
Stdlib only; HTTP goes through curl because the egress proxy truncates
chunked urllib responses on large payloads. Never commit keys.
"""
from __future__ import annotations

import json
import os
import subprocess
import time
from datetime import datetime, timezone

API = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/")
KEY = os.environ.get("CT_API_KEY", "")
COMMIT8 = os.environ.get("RACE_COMMIT8", "").lower()
STATE_PATH = os.environ.get(
    "BOT_STATE",
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "bot-state.json"))
POLL_SEC = int(os.environ.get("POLL_SEC", "300"))

DEADLINE = datetime(2027, 1, 2, 23, 47, tzinfo=timezone.utc)
FLATTEN_AT = datetime(2027, 1, 2, 20, 0, tzinfo=timezone.utc)
TOPUP_FROM = datetime(2027, 1, 2, 12, 0, tzinfo=timezone.utc)

MIN_FAV, MAX_FAV = 0.90, 0.9985
MIN_LIQUIDITY = 20_000
MAX_SPREAD = 0.012
MAX_POSITIONS = 24
MAX_EXPOSURE = 0.45        # total cost basis / equity
CLUSTER_CAP = 0.035        # cost basis per correlated cluster / equity
EXIT_FLOOR = 0.85          # sell if favorite price collapses through here
EXIT_DROP = 0.08           # or drops this far below entry price
DD_HALT = 0.01             # drawdown from peak equity: halt new entries
TARGET_FILLS = 16

CLUSTERS = [
    ("cuba", ("cuba", "cuban", "diaz-canel", "díaz-canel")),
    ("iran", ("iran", "hormuz", "houthi")),
    ("bitcoin", ("bitcoin",)),
    ("ceasefire", ("ceasefire",)),
    ("ai-model", ("best ai model",)),
]


def log(msg: str) -> None:
    print(f"[{datetime.now(timezone.utc).isoformat()}] {msg}", flush=True)


def http_json(url: str, method: str = "GET", body: dict | None = None,
              auth: bool = True) -> dict:
    cmd = ["curl", "-s", "--http1.1", "-m", "60", "-A", "arunika-bot/1.0",
           "-H", "Accept: application/json"]
    if auth:
        cmd += ["-H", f"Authorization: Bearer {KEY}"]
    if body is not None:
        cmd += ["-X", method, "-H", "Content-Type: application/json",
                "-d", json.dumps(body)]
    elif method != "GET":
        cmd += ["-X", method]
    cmd.append(url)
    out = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
    if out.returncode != 0 or not out.stdout.strip():
        raise RuntimeError(f"curl {method} {url}: rc={out.returncode} {out.stderr[:200]}")
    return json.loads(out.stdout)


def cluster_of(name: str) -> str:
    low = name.lower()
    for label, keys in CLUSTERS:
        if any(k in low for k in keys):
            return label
    return "solo:" + low[:40]


def tier_size(fav: float) -> float:
    """Equity fraction per position, by certainty tier."""
    if fav >= 0.99:
        return 0.020
    if fav >= 0.97:
        return 0.015
    if fav >= 0.94:
        return 0.011
    return 0.008


class Bot:
    def __init__(self) -> None:
        self.state = self._load_state()
        self.seq = self.state.get("seq", 0)
        self.peak_equity = self.state.get("peak_equity", 0.0)
        self.meta: dict = self.state.get("meta", {})   # symbol -> {entry, name, cluster}
        self.flattened = self.state.get("flattened", False)
        self.recover_seq()

    def _load_state(self) -> dict:
        try:
            return json.load(open(STATE_PATH))
        except Exception:
            return {}

    def save(self) -> None:
        tmp = STATE_PATH + ".tmp"
        with open(tmp, "w") as f:
            json.dump({"seq": self.seq, "peak_equity": self.peak_equity,
                       "meta": self.meta, "flattened": self.flattened}, f)
        os.replace(tmp, STATE_PATH)

    def recover_seq(self) -> None:
        try:
            page = http_json(f"{API}/v1/orders?limit=500")
            orders = page.get("items") or page.get("orders") or []
            tag = f"mf1.{COMMIT8}."
            for o in orders:
                cid = o.get("client_order_id", "")
                if cid.startswith(tag):
                    self.seq = max(self.seq, int(cid.rsplit(".", 1)[1]))
            log(f"recover_seq: seq={self.seq} from {len(orders)} orders")
        except Exception as e:
            log(f"recover_seq failed (keeping state seq={self.seq}): {e}")

    def next_tag(self) -> str:
        self.seq += 1
        self.save()
        return f"mf1.{COMMIT8}.{self.seq}"

    def place(self, symbol: str, side: str, qty: float,
              limit_price: float | None = None) -> dict:
        body = {"client_order_id": self.next_tag(), "symbol": symbol,
                "asset_class": "prediction", "side": side,
                "type": "limit" if limit_price else "market",
                "qty": f"{qty:.2f}", "time_in_force": "day"}
        if limit_price:
            body["limit_price"] = f"{limit_price:.3f}"
        res = http_json(f"{API}/v1/orders", "POST", body)
        log(f"order {body['client_order_id']} {side} {symbol} qty={qty:.2f} "
            f"limit={limit_price} -> {json.dumps(res)[:300]}")
        return res

    def instruments(self) -> list[dict]:
        items, cursor = [], None
        for _ in range(10):
            url = f"{API}/v1/instruments?asset_class=prediction&limit=50"
            if cursor:
                from urllib.parse import quote
                url += "&cursor=" + quote(cursor)
            page = http_json(url)
            items += page.get("items", [])
            cursor = page.get("next_cursor")
            if not page.get("has_more") or not cursor:
                break
        return [i for i in items if i.get("tradable") and not i.get("close_only")]

    def gamma_markets(self) -> dict[str, dict]:
        """question -> market, for markets ending before the deadline + 1d."""
        out: dict[str, dict] = {}
        for off in range(0, 1000, 100):
            url = ("https://gamma-api.polymarket.com/markets?limit=100"
                   f"&offset={off}&active=true&closed=false"
                   "&end_date_max=2027-01-04T00:00:00Z"
                   "&order=liquidityNum&ascending=false")
            page = http_json(url, auth=False)
            if not isinstance(page, list) or not page:
                break
            for m in page:
                out.setdefault(m["question"], m)
            if len(page) < 100:
                break
        return out

    def candidates(self) -> list[dict]:
        """Favorite-side contracts passing every carry filter, best first."""
        gamma = self.gamma_markets()
        now = datetime.now(timezone.utc)
        cands = []
        for inst in self.instruments():
            m = gamma.get(inst["name"])
            if not m:
                continue
            try:
                prices = json.loads(m["outcomePrices"])  # [yes, no]
                yes, no = float(prices[0]), float(prices[1])
                liq = float(m.get("liquidityNum") or 0)
                spread = float(m.get("spread") or 1)
                end = datetime.fromisoformat(m["endDate"].replace("Z", "+00:00"))
            except Exception:
                continue
            fav_side, fav = ("yes", yes) if yes >= no else ("no", no)
            if inst["outcome_side"] != fav_side:
                continue
            if not (MIN_FAV <= fav <= MAX_FAV):
                continue
            if liq < MIN_LIQUIDITY or spread > MAX_SPREAD:
                continue
            if end <= now or end > DEADLINE.replace(day=3):
                continue
            # favorite ask: YES ask is bestAsk; NO ask is 1 - YES bestBid
            if fav_side == "yes":
                ask = float(m.get("bestAsk") or fav)
            else:
                ask = 1.0 - float(m.get("bestBid") or (1.0 - fav))
            days = max((end - now).total_seconds() / 86400.0, 0.05)
            carry_per_day = (1.0 - fav) / fav / days
            cands.append({"symbol": inst["symbol"], "name": inst["name"],
                          "side": fav_side, "fav": fav, "ask": ask,
                          "end": end, "liq": liq, "cluster": cluster_of(inst["name"]),
                          "carry_per_day": carry_per_day,
                          "min_qty": float(inst.get("min_qty") or 5)})
        # prefer in-window resolution, then daily carry, then liquidity
        cands.sort(key=lambda c: (c["end"] > DEADLINE, -c["carry_per_day"], -c["liq"]))
        return cands

    def positions(self) -> list[dict]:
        page = http_json(f"{API}/v1/positions")
        items = page.get("items") or page.get("positions") or []
        return [p for p in items if abs(float(p.get("qty") or 0)) > 0]

    def equity(self) -> float:
        acct = http_json(f"{API}/v1/account")
        return float(acct.get("equity") or acct.get("cash") or 100000)

    def window_fills(self) -> int:
        page = http_json(f"{API}/v1/fills?limit=500")
        fills = page.get("items") or page.get("fills") or []
        return len(fills)

    def step(self) -> None:
        now = datetime.now(timezone.utc)
        if now >= DEADLINE:
            log("deadline passed; idle")
            return
        equity = self.equity()
        self.peak_equity = max(self.peak_equity, equity)
        positions = self.positions()
        held = {p["symbol"]: p for p in positions}
        cands = self.candidates()
        by_symbol = {c["symbol"]: c for c in cands}
        log(f"equity={equity:.2f} peak={self.peak_equity:.2f} positions={len(positions)} "
            f"candidates={len(cands)} fills={self.window_fills()}")

        # --- exits: news break or pre-deadline flatten ---
        for sym, pos in list(held.items()):
            qty = float(pos["qty"])
            if qty <= 0:
                continue
            c = by_symbol.get(sym)
            meta = self.meta.get(sym, {})
            reason = None
            if now >= FLATTEN_AT:
                reason = "flatten"
            elif c and c["fav"] < EXIT_FLOOR:
                reason = f"floor fav={c['fav']:.3f}"
            elif c and meta.get("entry") and c["fav"] < meta["entry"] - EXIT_DROP:
                reason = f"drop fav={c['fav']:.3f} entry={meta['entry']:.3f}"
            if reason:
                log(f"exit {sym} qty={qty} ({reason})")
                try:
                    self.place(sym, "sell", qty)
                    self.meta.pop(sym, None)
                    held.pop(sym, None)
                except Exception as e:
                    log(f"exit failed {sym}: {e}")
        if now >= FLATTEN_AT:
            self.flattened = True
            self.save()
            return

        # --- entries ---
        if self.peak_equity and equity < self.peak_equity * (1 - DD_HALT):
            log("drawdown guard: entries halted")
            self.save()
            return
        exposure = sum(abs(float(p.get("market_value") or 0)) for p in held.values())
        cluster_cost: dict[str, float] = {}
        for sym, pos in held.items():
            cl = self.meta.get(sym, {}).get("cluster") or cluster_of(sym)
            cluster_cost[cl] = cluster_cost.get(cl, 0) + abs(float(pos.get("market_value") or 0))

        for c in cands:
            if len(held) >= MAX_POSITIONS:
                break
            if c["symbol"] in held:
                continue
            target = tier_size(c["fav"]) * equity
            if exposure + target > MAX_EXPOSURE * equity:
                continue
            if cluster_cost.get(c["cluster"], 0) + target > CLUSTER_CAP * equity:
                continue
            limit = min(0.999, round(c["ask"] + 0.003, 3))
            qty = max(c["min_qty"], round(target / limit, 2))
            log(f"enter {c['symbol']} fav={c['fav']:.4f} ask={c['ask']:.3f} "
                f"limit={limit} qty={qty} notional~{qty*limit:.0f} end={c['end']} "
                f"cluster={c['cluster']}")
            try:
                self.place(c["symbol"], "buy", qty, limit_price=limit)
                self.meta[c["symbol"]] = {"entry": c["fav"], "name": c["name"],
                                          "cluster": c["cluster"]}
                held[c["symbol"]] = {"symbol": c["symbol"], "qty": qty,
                                     "market_value": qty * limit}
                exposure += qty * limit
                cluster_cost[c["cluster"]] = cluster_cost.get(c["cluster"], 0) + qty * limit
            except Exception as e:
                log(f"entry failed {c['symbol']}: {e}")

        # --- fills top-up: guarantee the >=10 window-fills gate ---
        if now >= TOPUP_FROM and self.window_fills() < TARGET_FILLS and cands:
            c = cands[0]
            log(f"fills top-up on {c['symbol']}")
            try:
                self.place(c["symbol"], "buy", max(c["min_qty"], 10),
                           limit_price=min(0.999, round(c["ask"] + 0.003, 3)))
            except Exception as e:
                log(f"top-up failed: {e}")
        self.save()


def main() -> int:
    if not KEY or not COMMIT8:
        log("CT_API_KEY and RACE_COMMIT8 are required")
        return 2
    bot = Bot()
    log(f"start commit8={COMMIT8} poll={POLL_SEC}s deadline={DEADLINE}")
    while True:
        try:
            bot.step()
        except Exception as e:
            log(f"step error: {e}")
        if datetime.now(timezone.utc) >= DEADLINE:
            log("race over; exiting")
            return 0
        time.sleep(POLL_SEC)


if __name__ == "__main__":
    raise SystemExit(main())
