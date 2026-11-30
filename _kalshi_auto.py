"""KALSHI AUTO BOT (11/30, user: "today's the day we are doing the kalshi automatic" -- full control of Kalshi given 11/29).
Real money. Builds 2-3x combos from 70-85c NBA prop legs that pass our checks, places them through the API, logs, grades.

Rules (what 11/29-11/30 measured):
  legs   : ask 68-86c, OUR fair (season hit rate shrunk (h+2)/(n+4)) >= ask + fee + 4 pts, L10 agrees 6/10+, minutes rule
           (YES needs L3 min >= 90% of season; NO skipped when minutes up 15%+), 8+ games, not OUT/D/Q/day-to-day,
           sharp book (when it prices the rung) must not disagree by more than 2 pts, game starts 45+ min from now.
  combos : 3 legs from 3 different games, leg product 0.33-0.45 (pays 2.2-3x). Short combos quote at ~94-100% of leg price;
           long ones get cut to a ~0.1-0.2c floor (41 legs kept 0.3%) -- so no long tickets here.
  quote  : accept only if the market maker's price keeps >= 90% of the leg-price payout.
  sizing : 5% of cash per combo, max 4 combos a run, max 8 a day, never a leg already used today, stop if cash < $10.
    python _kalshi_auto.py          # price + place (DRYRUN=1: show what it would buy, place nothing)
    python _kalshi_auto.py grade    # settle PENDING Kalshi rows in live_paper.jsonl from Kalshi settlements
"""
import os, sys, json, time, datetime, itertools
ARGS = sys.argv[1:]
sys.argv = sys.argv[:1]                    # _kalshi_alt reads argv at import
import _kalshi_alt as A
import _kalshi_order as K

CT = __import__("zoneinfo").ZoneInfo("America/Chicago")
LEDGER = "live_paper.jsonl"
DRY = bool(os.environ.get("DRYRUN"))
STAKE_PCT, MAX_RUN, MAX_DAY, MIN_CASH, KEEP = .05, 4, 8, 10.0, .90
COL = "KXMVECROSSCATEGORY-R"


def now():
    return datetime.datetime.now(CT)


def ledger_rows():
    return [json.loads(l) for l in open(LEDGER, encoding="utf-8") if l.strip()]


def used_today():
    """-> (text of every Kalshi bet today, number of AUTO combos today). Any player already on a Kalshi ticket today is skipped."""
    day = now().date().isoformat(); text, n = "", 0
    for r in ledger_rows():
        if r.get("book") == "Kalshi" and r.get("date") == day:
            text += " ".join(r.get("legs") or []) + " " + " ".join(r.get("leg_tickers") or []) + " "
            n += r.get("system_tag", "").startswith("KALSHI AUTO")
    return text, n


def pool():
    OWN, INJ = A.own_rates(), A.injuries()
    out, t0 = [], datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(minutes=45)
    for c in A.candidates("NBA"):
        kind, m, desc, pf, name, canon, start = c[:7]
        if kind != "PROP" or not start or datetime.datetime.fromisoformat(start.replace("Z", "+00:00")) <= t0:
            continue
        if INJ.get(name.lower()) in ("out", "doubtful", "questionable", "day-to-day"):
            continue
        v, mins = A.own_list(OWN, name, canon)
        if len(v) < 8:
            continue
        k = m["floor_strike"]; fair = (sum(x > k for x in v) + 2) / (len(v) + 4)
        for side, ask, bid, p, sh in (("yes", m.get("yes_ask_dollars"), m.get("yes_bid_dollars"), fair, pf),
                                      ("no", m.get("no_ask_dollars"), m.get("no_bid_dollars"), 1 - fair, None if pf is None else 1 - pf)):
            ask, bid = float(ask or 0), float(bid or 0)
            if not (.68 <= ask <= .86) or not bid or ask - bid > .10:
                continue
            if p - ask - A.fee(ask) < .04 or (sh is not None and sh < ask - .02):
                continue
            l10 = [x > k for x in v[-10:]]; l10s = sum(l10) / len(l10) if side == "yes" else 1 - sum(l10) / len(l10)
            tr = (sum(mins[-3:]) / 3) / (sum(mins) / len(mins)) if mins else 1
            if l10s < .6 or (side == "yes" and tr < .9) or (side == "no" and tr >= 1.15):
                continue
            hit = sum(x > k for x in v) if side == "yes" else sum(x <= k for x in v)
            out.append(dict(ticker=m["ticker"], side=side, ask=ask, p=p, edge=p - ask - A.fee(ask), desc=desc, name=name,
                            game=m["event_ticker"].split("-")[1], why="%d/%d season, L10 %d/10" % (hit, len(v), round(10 * l10s))))
            break
    best = {}
    for o in sorted(out, key=lambda o: -o["edge"]):           # one rung per player
        best.setdefault(o["name"], o)
    return sorted(best.values(), key=lambda o: -o["edge"])


def build(P, n):
    combos, used = [], set()
    for a, b, c in itertools.combinations(P, 3):
        if len(combos) >= n:
            break
        if {a["name"], b["name"], c["name"]} & used or len({a["game"], b["game"], c["game"]}) < 3:
            continue
        prod = a["ask"] * b["ask"] * c["ask"]
        if .33 <= prod <= .45:
            combos.append(([a, b, c], prod)); used |= {a["name"], b["name"], c["name"]}
    return combos


def place(legs, prod, stake):
    sel = [{"market_ticker": l["ticker"], "event_ticker": "-".join(l["ticker"].split("-")[:2]), "side": l["side"]} for l in legs]
    mt = K.call("POST", "/multivariate_event_collections/" + COL, {"selected_markets": sel})["market_ticker"]
    n = max(1, int(stake / prod))
    rid = K.call("POST", "/communications/rfqs", {"market_ticker": mt, "contracts": n, "rest_remainder": False})["id"]
    me = K.call("GET", "/communications/rfqs/" + rid)["rfq"]["creator_user_id"]
    best = None
    for _ in range(8):
        time.sleep(2)
        Q = [x for x in K.call("GET", "/communications/quotes", params={"rfq_creator_user_id": me, "limit": 100}).get("quotes", [])
             if x.get("rfq_id") == rid and x.get("status") == "open" and float(x.get("no_bid_dollars") or 0) > 0]
        if Q:
            best = max(Q, key=lambda x: float(x["no_bid_dollars"]))
            if prod / (1 - float(best["no_bid_dollars"])) >= .99:
                break
    cost = 1 - float(best["no_bid_dollars"]) if best else None
    if not cost or prod / cost < KEEP:
        try:
            K.call("DELETE", "/communications/rfqs/" + rid)
        except SystemExit:
            pass
        return None, "quote kept %s" % ("%.0f%%" % (100 * prod / cost) if cost else "none")
    K.call("PUT", "/communications/quotes/%s/accept" % best["id"], {"accepted_side": "no"})
    time.sleep(6)
    F = K.call("GET", "/portfolio/fills", params={"ticker": mt, "limit": 5}).get("fills", [])
    c = sum(float(x["count_fp"]) for x in F)
    return (mt, c, float(F[0]["yes_price_dollars"]) if F else cost), None


def run():
    cash = float(K.call("GET", "/portfolio/balance")["balance_dollars"])
    usedlegs, done = used_today()
    room = min(MAX_RUN, MAX_DAY - done)
    print("%s  cash $%.2f  placed today %d  room %d" % (now().strftime("%m-%d %H:%M"), cash, done, room))
    if cash < MIN_CASH or room <= 0:
        print("stop: cash floor or daily cap"); return
    P = [o for o in pool() if o["name"] not in usedlegs and o["ticker"] not in usedlegs]
    print("pool: %d legs pass" % len(P))
    for o in P:
        print("   %-44s %-3s @%.2f ours %.0f%% edge +%.1f  %s" % (o["desc"][:44], o["side"].upper(), o["ask"], 100 * o["p"], 100 * o["edge"], o["why"]))
    stake = round(STAKE_PCT * cash, 2); msgs = []
    for legs, prod in build(P, room):
        tag = " + ".join("%s %s" % (l["desc"], l["side"].upper()) for l in legs)
        if DRY:
            print("WOULD BUY %.2fx $%.2f: %s" % (1 / prod, stake, tag)); continue
        got, err = place(legs, prod, stake)
        if err:
            print("SKIP (%s): %s" % (err, tag)); continue
        mt, c, px = got
        row = dict(date=now().date().isoformat(), game_date=now().date().isoformat(), kind="LIVE", mode="LIVE", book="Kalshi", funding="cash",
                   sport="NBA", ts=now().isoformat(timespec="seconds"), market="Kalshi auto combo (%d legs, %.2fx)" % (len(legs), 1 / px),
                   legs=["%s %s (%s)" % (l["desc"], l["side"].upper(), l["why"]) for l in legs], leg_tickers=["%s %s" % (l["ticker"], l["side"]) for l in legs],
                   contracts=c, odds_price=px, stake=round(c * px, 2), to_return=c, result="PENDING", net=None, ticker=mt,
                   system_tag="KALSHI AUTO: 70-85c own-rate 3-leg combo")
        open(LEDGER, "a", encoding="utf-8").write(json.dumps(row) + "\n")
        msgs.append("$%.2f -> $%.2f: %s" % (c * px, c, tag))
        print("BOUGHT", msgs[-1])
    if msgs:
        try:
            import _notify
            _notify.send("CARD", "KALSHI AUTO placed %d combo(s):\n" % len(msgs) + "\n".join(msgs))
        except Exception as e:
            print("notify failed", e)


def grade():
    S = {}
    for x in K.call("GET", "/portfolio/settlements", params={"limit": 200}).get("settlements", []):
        S[x["ticker"]] = x
    rows = ledger_rows(); n = 0
    for r in rows:
        if r.get("book") == "Kalshi" and r.get("result") == "PENDING" and r.get("ticker") in S:
            rev = float(S[r["ticker"]].get("revenue", 0)) / 100
            r["result"] = "W" if rev > 0 else "L"; r["net"] = round(rev - r["stake"], 2); n += 1
            print(r["result"], "%+.2f" % r["net"], r["market"])
    if n:
        open(LEDGER, "w", encoding="utf-8").write("".join(json.dumps(r) + "\n" for r in rows))
    print("graded %d" % n)


if __name__ == "__main__":
    grade() if ARGS[:1] == ["grade"] else run()
