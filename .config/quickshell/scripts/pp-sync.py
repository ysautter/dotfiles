#!/usr/bin/env python3
"""Export the Markets data (scripts/markets.py: holdings, Kraken, cash,
watchlist) as a Portfolio Performance file (binary .portfolio, the only format
the mobile app reads) and upload it to Nextcloud via WebDAV. One-way: edits
made to the file elsewhere are overwritten.

markets.py only knows current balances, Portfolio Performance needs
transactions. So a ledger (~/.local/share/quickshell/pp-ledger.json) keeps
them: the first run books every holding at its configured cost (without cost:
at market value), later runs book the difference: more/fewer shares =
delivery in/out at market value (or at the change of "cost"), cash =
deposit/removal (net per day). The ledger is local, so run this on ONE machine.

Config "nextcloud" (private.json): url (WebDAV folder), username, password or
passwordCommand, optional file (default Markets.portfolio) and filePassword
(AES-256, needs python-cryptography).

  pp-sync.py              update the ledger, build the file, upload it
  pp-sync.py build FILE   write the file locally; ledger and server untouched
"""
import base64
import fcntl
import io
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone

import markets
import qsconf

LEDGER = os.path.join(os.path.dirname(qsconf.PRIVATE), "pp-ledger.json")
HERE = os.path.dirname(os.path.abspath(__file__))
FILE_VERSION = 66           # model version; older than current so that older apps can read it
QUOTE = SHARE = 10 ** 8     # fixed-point factors of Portfolio Performance
AMOUNT = 100
INBOUND, OUTBOUND, DEPOSIT, REMOVAL = 2, 3, 6, 7    # PTransaction.Type
NAMESPACE = uuid.UUID("5d0f3c1e-7f0b-4a53-9b0e-3f3c1b6f2a10")


class Fail(Exception):
    pass


def uid(*parts):
    return str(uuid.uuid5(NAMESPACE, "/".join(map(str, parts))))


# ---- protobuf (client.proto of Portfolio Performance) ---------------------------

def varint(n):
    n &= (1 << 64) - 1
    out = bytearray()
    while n > 127:
        out.append(n & 127 | 128)
        n >>= 7
    out.append(n)
    return bytes(out)


def msg(*fields):
    """(number, value) pairs -> message; None is skipped"""
    out = bytearray()
    for num, v in fields:
        if v is None:
            continue
        if isinstance(v, int):
            out += varint(num << 3) + varint(v)
        else:
            v = v.encode() if isinstance(v, str) else v
            out += varint(num << 3 | 2) + varint(len(v)) + v
    return bytes(out)


def epoch_day(iso):
    return (date.fromisoformat(iso) - date(1970, 1, 1)).days


# ---- prices ---------------------------------------------------------------------

def yahoo_history(ticker):
    """-> ({iso date: close}, currency), daily closes of the last two years"""
    url = markets.URL.format(urllib.parse.quote(ticker)).replace("range=1mo", "range=2y")
    req = urllib.request.Request(url, headers={"User-Agent": qsconf.UA})
    with urllib.request.urlopen(req, timeout=20) as r:
        res = json.load(r)["chart"]["result"][0]
    meta = res["meta"]
    cur, scale = meta.get("currency") or "", 1
    if cur in ("GBp", "GBX"):
        cur, scale = "GBP", 0.01
    closes = res["indicators"]["quote"][0].get("close") or []
    offset = meta.get("gmtoffset", 0)
    return {day(t + offset): c * scale for t, c in zip(res.get("timestamp") or [], closes)
            if c is not None}, cur


def day(ts):
    return datetime.fromtimestamp(ts, timezone.utc).date().isoformat()


def load_security(symbol, q, name):
    """quote from markets.py -> security incl. price history"""
    sec = {"name": name, "currency": q["currency"], "type": q["type"], "feed": None,
           "ticker": q["ticker"], "prices": {}, "latest": [day(q["time"] or time.time()), q["price"]]}
    if markets.kind(symbol) == "ID_ISIN":
        sec["isin"] = symbol.upper()
    elif markets.kind(symbol):
        sec["wkn"] = symbol.upper()
    ticker = q["ticker"]
    if symbol.startswith("kraken:"):
        ticker = f"{symbol[7:]}-{q['currency']}"
    try:
        prices, cur = yahoo_history(ticker)
        last = prices[max(prices)]
        # the same ticker can be a different coin on Yahoo: compare the price
        if symbol.startswith("kraken:") and (cur != q["currency"] or abs(last / q["price"] - 1) > 0.05):
            raise ValueError("different coin")
        sec.update(ticker=ticker, feed="YAHOO", prices=prices)
    except Exception:  # noqa: BLE001 - use the month of closes that markets.py has
        if symbol.startswith("kraken:"):        # daily candles without gaps
            n = len(q["spark"])
            sec["prices"] = {day(q["time"] - (n - 1 - i) * 86400): c for i, c in enumerate(q["spark"])}
    return sec


# ---- ledger ---------------------------------------------------------------------

def book(txs, kind, amount, shares=None):
    """append a transaction, merged with one of the same kind from today"""
    today = date.today().isoformat()
    last = txs[-1] if txs else None
    if last and last["date"] == today and last["type"] == kind:
        last["amount"] = round(last["amount"] + amount, 2)
        if shares is not None:
            last["shares"] += shares
        return
    txs.append({"id": str(uuid.uuid4()), "date": today, "type": kind,
                "amount": round(amount, 2), "shares": shares})


def update_positions(ledger, holdings, quotes, fx, base, secs):
    current = {}
    for h in holdings:
        q = quotes[h["symbol"]]
        cur = current.setdefault(h["symbol"], {"shares": 0, "cost": None})
        cur["shares"] += round(h["quantity"] * SHARE)
        cur["depot"] = "Kraken" if h.get("source") == "kraken" else "Depot"
        if h.get("cost") is not None:           # total cost -> currency of the security
            cost = h["cost"] * fx.get(h.get("currency", base), 1) / fx.get(q["currency"], 1)
            cur["cost"] = (cur["cost"] or 0) + cost
    positions = ledger["positions"]
    for sym, cur in current.items():
        pos = positions.setdefault(sym, {"shares": 0, "cost": None, "txs": []})
        pos.update(depot=cur["depot"], security=secs[sym])
        delta = cur["shares"] - pos["shares"]
        cost, old = cur["cost"], pos["cost"]
        market = abs(delta) / SHARE * quotes[sym]["price"]
        if delta > 0:
            added = cost - (old or 0) if cost is not None and (old is not None or not pos["shares"]) else None
            book(pos["txs"], INBOUND, added if added and added > 0 else market, delta)
        elif delta < 0:
            book(pos["txs"], OUTBOUND, market, -delta)
        elif cost is not None and secs[sym]["currency"] == base:
            # only the cost was corrected (a cost converted from another
            # currency also moves with the exchange rate, so ignore that one)
            change = cost - (old if old is not None else sum(
                t["amount"] for t in pos["txs"] if t["type"] == INBOUND))
            inbound = next((t for t in reversed(pos["txs"]) if t["type"] == INBOUND), None)
            if inbound and abs(change) >= 0.01:
                inbound["amount"] = max(0, round(inbound["amount"] + change, 2))
        pos.update(shares=cur["shares"], cost=cost)
    for sym, pos in positions.items():          # sold completely
        if sym not in current and pos["shares"] > 0:
            price = secs[sym]["latest"][1] if sym in secs else pos["security"]["latest"][1]
            book(pos["txs"], OUTBOUND, pos["shares"] / SHARE * price, pos["shares"])
            pos.update(shares=0, cost=None)


def update_cash(ledger, cash):
    today = date.today().isoformat()
    current = {}
    for c in cash:
        e = current.setdefault(c["name"], {"currency": c["currency"], "amount": 0})
        e["amount"] += c["amount"]
    for name in set(ledger["cash"]) - set(current):
        current[name] = {"currency": ledger["cash"][name]["currency"], "amount": 0}
    for name, c in current.items():
        acc = ledger["cash"].setdefault(name, {"currency": c["currency"], "txs": []})
        if acc["currency"] != c["currency"]:
            raise Fail(f"currency of cash account {name} changed, use a new name")
        before = sum(t["amount"] for t in acc["txs"] if t["date"] != today)
        delta = round(c["amount"] - before, 2)
        old = next((t for t in acc["txs"] if t["date"] == today), None)
        acc["txs"] = [t for t in acc["txs"] if t["date"] != today]
        if delta:                               # signed; one net booking per day
            acc["txs"].append({"id": old["id"] if old else str(uuid.uuid4()), "date": today,
                               "amount": delta})


# ---- file -----------------------------------------------------------------------

def build(base, positions, cash, watch):
    now = msg((1, int(time.time())))
    fields = [(1, FILE_VERSION)]

    # one security per ticker (BTC on the watchlist = BTC at Kraken)
    secs = {}
    for s in [p["security"] for p in positions.values()] + watch:
        known = secs.setdefault(s["ticker"], dict(s))
        for k in ("isin", "wkn"):
            if s.get(k):
                known[k] = s[k]
    for t, s in secs.items():
        prices = [(13, msg((1, epoch_day(d)), (2, round(p * QUOTE))))
                  for d, p in sorted(s["prices"].items())]
        d, p = s["latest"]
        # indices and exchange rates have no currency in Portfolio Performance
        currency = None if s["type"] in ("INDEX", "CURRENCY") else s["currency"]
        fields.append((2, msg(
            (1, uid("security", t)), (3, s["name"]), (4, currency), (7, s.get("isin")),
            (8, t), (9, s.get("wkn")), (11, s["feed"]), *prices,
            (16, msg((1, epoch_day(d)), (2, round(p * QUOTE)), (3, -1), (4, -1), (5, -1))),
            (21, now))))

    depots = list(dict.fromkeys(p["depot"] for p in positions.values()))
    accounts = dict(cash) or {"Cash": {"currency": base, "txs": []}}
    for name, a in accounts.items():
        fields.append((3, msg((1, uid("account", name)), (2, name), (3, a["currency"]), (7, now))))
    for name in depots:
        ref = next((a for a in accounts if a.startswith("Kraken") == (name == "Kraken")),
                   next(iter(accounts)))
        fields.append((4, msg((1, uid("portfolio", name)), (2, name), (5, uid("account", ref)), (7, now))))

    def when(t):
        return msg((1, epoch_day(t["date"]) * 86400))
    for p in positions.values():
        for t in p["txs"]:
            fields.append((5, msg(
                (1, t["id"]), (2, t["type"]), (4, uid("portfolio", p["depot"])), (9, when(t)),
                (10, p["security"]["currency"]), (11, round(t["amount"] * AMOUNT)), (12, t["shares"]),
                (14, uid("security", p["security"]["ticker"])), (16, now))))
    for name, a in accounts.items():
        for t in a["txs"]:
            fields.append((5, msg(
                (1, t["id"]), (2, DEPOSIT if t["amount"] > 0 else REMOVAL), (3, uid("account", name)),
                (9, when(t)), (10, a["currency"]), (11, round(abs(t["amount"]) * AMOUNT)), (16, now))))

    if watch:
        fields.append((7, msg((1, "Watchlist"), *[
            (2, u) for u in dict.fromkeys(uid("security", s["ticker"]) for s in watch)])))
    fields.append((12, base))
    return b"PPPBV1" + msg(*fields)


def pack(data, password):
    """zip container, or AES-256 container (ClientFactory.Decryptor) with a password"""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("data" if password else "data.portfolio", data)
    if not password:
        return buf.getvalue()
    import hashlib
    from cryptography.hazmat.primitives import padding
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    salt = bytes(b & 255 for b in (112, 67, 103, 107, -92, -125, -112, -95,
                                   -97, -114, 117, -56, -53, -69, -25, -28))
    key = hashlib.pbkdf2_hmac("sha1", password.encode(), salt, 65536, 32)
    iv = os.urandom(16)
    plain = (2).to_bytes(4, "big") + FILE_VERSION.to_bytes(4, "big") + buf.getvalue()
    pad = padding.PKCS7(128).padder()
    enc = Cipher(algorithms.AES(key), modes.CBC(iv)).encryptor()
    return b"PORTFOLIO\x01" + iv + enc.update(pad.update(plain) + pad.finalize()) + enc.finalize()


def upload(cfg, data, first):
    pw = cfg.get("password")
    if not pw and cfg.get("passwordCommand"):
        pw = subprocess.run(cfg["passwordCommand"], shell=True, capture_output=True,
                            text=True, check=True).stdout.strip()
    if not (cfg.get("url", "").startswith("https://") and cfg.get("username") and pw):
        raise Fail("set nextcloud.url (https), username and password in private.json")
    name = cfg.get("file", "Markets.portfolio")
    url = cfg["url"].rstrip("/") + "/" + urllib.parse.quote(name)
    auth = base64.b64encode(f"{cfg['username']}:{pw}".encode()).decode()
    headers = {"Authorization": "Basic " + auth, "Content-Type": "application/octet-stream",
               "User-Agent": qsconf.UA}
    if first:
        headers["If-None-Match"] = "*"          # never replace a file that is not ours
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data=data, method="PUT", headers=headers),
                                    timeout=60) as r:
            return name, r.status
    except urllib.error.HTTPError as e:
        hint = f" ({name} already exists, set nextcloud.file)" if e.code == 412 else ""
        raise Fail(f"upload: HTTP {e.code} {e.reason}{hint}") from None


def save_ledger(ledger):
    tmp = LEDGER + ".tmp"
    with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
        json.dump(ledger, f, indent=1, ensure_ascii=False)
    os.replace(tmp, LEDGER)


def load_ledger():
    try:
        with open(LEDGER, encoding="utf-8") as f:
            return json.load(f)                 # broken file: stop, do not start over
    except FileNotFoundError:
        return {"positions": {}, "cash": {}, "uploaded": False}


def main(args):
    cfg = qsconf.load()
    mcfg, nc = cfg.get("markets", {}), cfg.get("nextcloud", {})
    out = args[1] if args[:1] == ["build"] and len(args) == 2 else None
    if args and not out:
        raise Fail("usage: pp-sync.py [build FILE]")

    r = subprocess.run([sys.executable, os.path.join(HERE, "markets.py")],
                       capture_output=True, text=True, timeout=240)
    if r.returncode:
        raise Fail("markets.py: " + (r.stderr.strip().splitlines() or ["failed"])[-1])
    m = json.loads(r.stdout)
    base, fx, quotes = m["base"], m["fx"], m["quotes"]
    holdings = [h for h in mcfg.get("holdings", []) if h.get("symbol")] + m["holdings"]

    # incomplete data would be booked as a sale / withdrawal: skip this run instead
    wanted = {h["symbol"] for h in holdings}
    broken = {k: e for k, e in m["errors"].items()
              if k in wanted or k in ("Kraken", "Actual Budget") or k.endswith(f"{base}=X")}
    if broken or not holdings:
        raise Fail("incomplete market data, nothing synced: " + (json.dumps(broken) if broken else "no holdings"))

    names = {h["symbol"]: h["name"] for h in holdings if h.get("name")}
    entries = [w if isinstance(w, dict) else {"symbol": w} for w in mcfg.get("watchlist", [])]
    watched = [w["symbol"] for w in entries if w["symbol"] in quotes]
    names = {**{w["symbol"]: w["name"] for w in entries if w.get("name")}, **names}
    symbols = list(dict.fromkeys([h["symbol"] for h in holdings] + watched))
    with ThreadPoolExecutor(max_workers=6) as ex:
        secs = dict(zip(symbols, ex.map(
            lambda s: load_security(s, quotes[s], names.get(s, quotes[s]["name"])), symbols)))

    ledger = load_ledger()
    update_positions(ledger, holdings, quotes, fx, base, secs)
    update_cash(ledger, m["cash"])
    data = pack(build(base, ledger["positions"], ledger["cash"], [secs[s] for s in watched]),
                nc.get("filePassword"))
    if out:
        with open(os.open(out, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as f:
            f.write(data)
        print(f"{out}: {len(data)} bytes")
        return
    save_ledger(ledger)
    name, status = upload(nc, data, not ledger["uploaded"])
    if not ledger["uploaded"]:
        ledger["uploaded"] = True
        save_ledger(ledger)
    print(f"uploaded {name}: {len(data)} bytes, HTTP {status}")


if __name__ == "__main__":
    os.makedirs(os.path.dirname(LEDGER), exist_ok=True)
    with open(LEDGER + ".lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            main(sys.argv[1:])
        except (Fail, OSError, subprocess.SubprocessError) as e:
            sys.exit(f"pp-sync: {e}")
