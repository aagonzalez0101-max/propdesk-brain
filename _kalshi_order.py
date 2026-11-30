"""KALSHI ORDERS (11/29). Real money. Key: kalshi.key (Ed25519 PEM, gitignored) + KALSHI_KEY_ID in .env (gitignored).
Never prints the key. Every order is shown first and only sent with --yes (the user's explicit yes).

    python _kalshi_order.py balance                      # read-only: cash + portfolio value (proves the key works)
    python _kalshi_order.py positions                    # open positions
    python _kalshi_order.py orders                       # resting orders
    python _kalshi_order.py buy TICKER yes|no COUNT MAXPRICE_CENTS          # preview only
    python _kalshi_order.py buy TICKER yes|no COUNT MAXPRICE_CENTS --yes    # SEND
    python _kalshi_order.py cancel ORDER_ID
"""
import sys, os, time, json, base64, uuid, requests
from cryptography.hazmat.primitives.serialization import load_pem_private_key
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.hazmat.primitives import hashes

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = "https://api.elections.kalshi.com"
PREFIX = "/trade-api/v2"


def key_id():
    if os.environ.get("KALSHI_KEY_ID"):
        return os.environ["KALSHI_KEY_ID"].strip()
    for line in open(os.path.join(HERE, ".env"), encoding="utf-8"):
        if line.strip().startswith("KALSHI_KEY_ID="):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    sys.exit("KALSHI_KEY_ID missing from .env")


KEY = load_pem_private_key(open(os.path.join(HERE, "kalshi.key"), "rb").read(), None)


def sign(msg):
    if isinstance(KEY, Ed25519PrivateKey):
        sig = KEY.sign(msg)
    else:
        sig = KEY.sign(msg, padding.PSS(mgf=padding.MGF1(hashes.SHA256()), salt_length=padding.PSS.DIGEST_LENGTH), hashes.SHA256())
    return base64.b64encode(sig).decode()


def call(method, path, body=None, params=None):
    ts = str(int(time.time() * 1000))
    full = PREFIX + path
    h = {"KALSHI-ACCESS-KEY": key_id(), "KALSHI-ACCESS-TIMESTAMP": ts,
         "KALSHI-ACCESS-SIGNATURE": sign((ts + method + full).encode()), "Content-Type": "application/json"}
    r = requests.request(method, BASE + full, headers=h, params=params, data=json.dumps(body) if body else None, timeout=30)
    if r.status_code >= 400:
        sys.exit("HTTP %d: %s" % (r.status_code, r.text[:500]))
    return r.json() if r.text else {}


def market(ticker):
    return requests.get(BASE + PREFIX + "/markets/" + ticker, timeout=30).json()["market"]


if __name__ == "__main__":
    a = sys.argv[1:]
    if not a:
        sys.exit(__doc__)
    if a[0] == "balance":
        b = call("GET", "/portfolio/balance")
        print("cash $%.2f   portfolio value $%.2f" % (b.get("balance", 0) / 100, b.get("portfolio_value", 0) / 100))
    elif a[0] == "positions":
        p = call("GET", "/portfolio/positions", params={"count_filter": "position", "limit": 200})
        for x in p.get("market_positions", []):
            print(x.get("ticker"), "contracts", x.get("position_fp"), "cost $%s" % x.get("market_exposure_dollars"))
    elif a[0] == "orders":
        for o in call("GET", "/portfolio/orders", params={"status": "resting"}).get("orders", []):
            print(o["order_id"], o["ticker"], o["side"], o.get("remaining_count"), o.get("yes_price"), o.get("no_price"))
    elif a[0] == "cancel":
        print(call("DELETE", "/portfolio/orders/" + a[1]))
    elif a[0] == "buy":
        ticker, side, count, px = a[1], a[2].lower(), int(a[3]), int(a[4])
        assert side in ("yes", "no") and 1 <= px <= 99 and count >= 1
        m = market(ticker)
        ask = m.get("%s_ask_dollars" % side)
        print("ORDER  %s  BUY %s x%d  limit %dc  (cost up to $%.2f + fee)  | %s | ask now %s" % (
            ticker, side.upper(), count, px, count * px / 100, m.get("title"), ask))
        if "--yes" not in a:
            sys.exit("preview only -- add --yes to send")
        body = {"ticker": ticker, "action": "buy", "side": side, "count": count, "type": "limit",
                "client_order_id": str(uuid.uuid4()), ("yes_price" if side == "yes" else "no_price"): px}
        o = call("POST", "/portfolio/orders", body).get("order", {})
        print("SENT  id %s  status %s  filled %s" % (o.get("order_id"), o.get("status"), o.get("fill_count")))
