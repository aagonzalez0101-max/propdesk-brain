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
    python _kalshi_auto.py ladder [status]   # one ~1.5x rung a day (from 12/3), whole stack (kalshi_ladder_live.json)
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
SPORTS_ON = ("NBA", "NHL")                 # NHL live 12/3 (user: NBA never got a long paper run either); off if NHL legs < 75% after 20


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
    cands = []
    for sp in SPORTS_ON:                                   # 12/2: NHL props added (paper 68-86c 22-4, same filters as NBA)
        try:
            cands += [(sp,) + tuple(c) for c in A.candidates(sp)]
        except Exception as e:
            print("  %s candidates failed: %s" % (sp, str(e)[:80]))
    for c in cands:
        sp = c[0]; kind, m, desc, pf, name, canon, start = c[1:8]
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
                            game=m["event_ticker"].split("-")[1], sport=sp, why="%d/%d season, L10 %d/10" % (hit, len(v), round(10 * l10s))))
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
                   sport="+".join(sorted({l.get("sport", "NBA") for l in legs})), ts=now().isoformat(timespec="seconds"), market="Kalshi auto combo (%d legs, %.2fx)" % (len(legs), 1 / px),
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


# ---------------- LADDER (12/1, user: "$10 start, build it and place rung 1") ----------------
# One rung a day, the whole stack rides a ~2x combo of 2 (else 3) legs from the measured 68-86c band (paper: legs 86.2% vs
# 73.6% price, n=87, 11/24-11/30). Rung 4 win -> bank half. Bust -> restart at START. State: kalshi_ladder_live.json.
# 12/2 SWITCH TO ~1.5x (user: "yes switch it to 1.5x starting tomorrow"). Paper 11/24-11/29, 1,438 graded single Kalshi legs: 68-78c
# won 83.6% at 72c (+12.6%/bet, n=128; spreads/ML in that band 82.4%, +10.3%, n=51); 55-68c LOST 10%. So a rung is now EITHER one leg
# at 68-74c (1.35-1.47x: prop, spread or ML) OR two legs at 78-86c whose product pays 1.39-1.61x. Bank half at rungs 5 and 8.
LADDER = "kalshi_ladder_live.json"
L_START, L_BANK_AT, L_LO, L_HI = 10.0, (5, 8), .62, .72          # 2-leg product band (1.39-1.61x)
L1_LO, L1_HI = .68, .74                                         # single-leg band (1.35-1.47x)
L2_LEG_LO, L2_LEG_HI = .78, .86                                 # each leg of a 2-leg rung


def lstate():
    if os.path.exists(LADDER):
        return json.load(open(LADDER, encoding="utf-8"))
    return dict(start=L_START, stack=L_START, rung=0, banked=0.0, busts=0, pending=None, history=[])


def lsave(S):
    json.dump(S, open(LADDER, "w", encoding="utf-8"), indent=1)


def team_legs():
    """12/2: NBA moneyline + spread rungs priced off the Pinnacle de-vig (A.candidates), 68-86c, sharp fair >= ask + fee + 2 pts."""
    out, t0 = [], datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(minutes=45)
    for c in A.candidates("NBA"):
        kind, m, desc, pf, _, _, start = c[:7]
        if kind not in ("ML", "SPREAD") or pf is None or not start or datetime.datetime.fromisoformat(start.replace("Z", "+00:00")) <= t0:
            continue
        for side, ask, bid, p in (("yes", m.get("yes_ask_dollars"), m.get("yes_bid_dollars"), pf), ("no", m.get("no_ask_dollars"), m.get("no_bid_dollars"), 1 - pf)):
            ask, bid = float(ask or 0), float(bid or 0)
            if not (.68 <= ask <= .86) or not bid or ask - bid > .06 or p - ask - A.fee(ask) < .02:
                continue
            out.append(dict(ticker=m["ticker"], side=side, ask=ask, p=p, edge=p - ask - A.fee(ask), desc=desc, name=m["event_ticker"],
                            game=m["event_ticker"].split("-")[1], sport="NBA", why="%s, sharp fair %.0f%%" % (kind, 100 * p)))
    return out


def lbuild(P):
    """-> (legs, price, ev): best single leg at 68-74c, or best 2 legs (78-86c each, different games) paying 1.39-1.61x."""
    best = None
    for c in P:
        if L1_LO <= c["ask"] <= L1_HI:
            ev = c["p"] / (c["ask"] + A.fee(c["ask"]))
            if best is None or ev > best[2]:
                best = ([c], c["ask"], ev)
    Q = [c for c in P if L2_LEG_LO <= c["ask"] <= L2_LEG_HI]
    for a, b in itertools.combinations(Q, 2):
        if a["game"] == b["game"] or a["name"] == b["name"]:
            continue
        prod = a["ask"] * b["ask"]
        if L_LO <= prod <= L_HI:
            ev = (a["p"] / a["ask"]) * (b["p"] / b["ask"])
            if best is None or ev > best[2]:
                best = ([a, b], prod, ev)
    return best


def place_single(leg, stake):
    """one Kalshi market, limit buy at the ask, immediate-or-cancel (never leaves a resting order)"""
    px = int(round(leg["ask"] * 100)); n = max(1, int(stake / (leg["ask"] + A.fee(leg["ask"]))))
    body = {"ticker": leg["ticker"], "action": "buy", "side": leg["side"], "count": n, "type": "limit", "time_in_force": "immediate_or_cancel",
            "client_order_id": str(__import__("uuid").uuid4()), ("yes_price" if leg["side"] == "yes" else "no_price"): px}
    o = K.call("POST", "/portfolio/orders", body).get("order", {})
    time.sleep(3)
    F = K.call("GET", "/portfolio/fills", params={"ticker": leg["ticker"], "limit": 20}).get("fills", [])
    F = [f for f in F if f.get("order_id") == o.get("order_id")]
    c = sum(float(f.get("count_fp") or f.get("count") or 0) for f in F)
    if not c:
        return None, "no fill at %dc" % px
    return (leg["ticker"], c, px / 100), None


def ladder():
    S = lstate()
    if S["pending"]:
        grade()
        row = next((r for r in ledger_rows() if r.get("ticker") == S["pending"]["ticker"]), None)
        res = row and row.get("result")
        if res == "W":
            S["rung"] += 1; S["stack"] = round(float(row["to_return"]), 2)
            S["history"].append(dict(day=S["pending"]["day"], rung=S["rung"], result="W", stack=S["stack"]))
            if S["rung"] in L_BANK_AT:
                half = round(S["stack"] / 2, 2); S["banked"] = round(S["banked"] + half, 2); S["stack"] = round(S["stack"] - half, 2)
                print("RUNG %d HIT -> banked $%.2f" % (S["rung"], half))
            S["pending"] = None
        elif res == "L":
            S["history"].append(dict(day=S["pending"]["day"], rung=S["rung"] + 1, result="L", stack=0))
            S["busts"] += 1; S["rung"] = 0; S["stack"] = S["start"]; S["pending"] = None
            print("BUST -> restart at $%.2f" % S["start"])
        else:
            print("rung %d still PENDING (%s)" % (S["rung"] + 1, S["pending"]["ticker"])); lsave(S); return
        lsave(S)
    print("LADDER  rung %d  stack $%.2f  banked $%.2f  busts %d" % (S["rung"], S["stack"], S["banked"], S["busts"]))
    if ARGS[1:2] == ["status"]:
        return
    if any(h["day"] == now().date().isoformat() for h in S["history"]):
        print("already played a rung today"); return
    usedlegs, _ = used_today()
    P = [o for o in pool() + team_legs() if o["name"] not in usedlegs and o["ticker"] not in usedlegs]
    b = lbuild(P)
    if not b:
        print("no ~1.5x rung from %d clean legs -- skip today" % len(P)); return
    legs, prod, ev = b
    tag = " + ".join("%s %s (%s, @%.2f ours %.0f%%)" % (l["desc"], l["side"].upper(), l["why"], l["ask"], 100 * l["p"]) for l in legs)
    print("RUNG %d: $%.2f on %.2fx (model EV x%.2f): %s" % (S["rung"] + 1, S["stack"], 1 / prod, ev, tag))
    if DRY:
        return
    got, err = place_single(legs[0], S["stack"]) if len(legs) == 1 else place(legs, prod, S["stack"])
    if err:
        print("SKIP (%s)" % err); return
    mt, c, px = got
    row = dict(date=now().date().isoformat(), game_date=now().date().isoformat(), kind="LIVE", mode="LIVE", book="Kalshi", funding="cash (ladder)",
               sport="NBA", ts=now().isoformat(timespec="seconds"), market="Kalshi LADDER rung %d (%d legs, %.2fx)" % (S["rung"] + 1, len(legs), 1 / px),
               legs=["%s %s (%s)" % (l["desc"], l["side"].upper(), l["why"]) for l in legs], leg_tickers=["%s %s" % (l["ticker"], l["side"]) for l in legs],
               contracts=c, odds_price=px, stake=round(c * px, 2), to_return=c, result="PENDING", net=None, ticker=mt,
               system_tag="KALSHI LADDER 1.5x: 1 leg 68-74c or 2 legs 78-86c (from 12/3)")
    open(LEDGER, "a", encoding="utf-8").write(json.dumps(row) + "\n")
    S["pending"] = dict(day=now().date().isoformat(), ticker=mt, stake=row["stake"], to_return=c); lsave(S)
    print("BOUGHT rung %d: $%.2f -> $%.2f" % (S["rung"] + 1, row["stake"], c))


if __name__ == "__main__":
    grade() if ARGS[:1] == ["grade"] else ladder() if ARGS[:1] == ["ladder"] else run()
