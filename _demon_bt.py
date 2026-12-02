"""DEMON BACKTEST (12/2, user: "with our model of proj, has there been a time we hit a demon ... like maybe a crazy two man for 10x").
Demons are MORE-only lines set ABOVE the standard. For every NBA demon line PP posted (lines.db, kind='demon', every rung), project the
player with gate 5's projection (season rate per minute x average minutes of his last 5, AS-OF the day) and grade vs the box.
Question 1: when our projection is ABOVE the demon line, how often does it hit?   Question 2: the best 2 a day as a 2-pick -- how often?
PP's demon payouts vary per line (not archived), so the result is shown as the multiplier the slip NEEDS to break even.
    python _demon_bt.py
"""
import sqlite3, datetime, collections, statistics, math
import _stack as S

CT = S.CT


def main():
    L = sqlite3.connect("lines.db"); c = sqlite3.connect("sports.db")
    ST = S.stats_for("nba")
    G = collections.defaultdict(list)                        # player -> [(date, min, stats)]
    for d, p, mn, *v in c.execute("select b.date, b.player, b.min, " + ",".join("b." + k for k in S.COLS) +
                                  " from nba_box b join nba_games g using(game_id) where g.season='2026-27' and g.stype='regular' and b.min>0 order by b.date"):
        G[S.nn(p)].append((d[:10], mn, dict(zip(S.COLS, [x or 0 for x in v]))))
    lines = {}
    for pl, st, ln, start, ls in L.execute("select player, stat, line, start, last_seen from pp where league=7 and kind='demon'"):
        if st not in ST or not start: continue
        day = datetime.datetime.fromisoformat(start).astimezone(CT).date().isoformat()
        k = (day, S.nn(pl), st, ln)
        if k not in lines or (ls or "") > lines[k][1]:
            lines[k] = (pl, ls or "")
    rows = []
    for (day, p, st, ln), (pl, _) in lines.items():
        gs = G.get(p, []); prior = [g for g in gs if g[0] < day]; today = [g for g in gs if g[0] == day]
        if len(prior) < 5 or not today: continue
        e = ST[st]; v = [S.val(g[2], e) for g in prior]; m = [g[1] for g in prior]
        proj = sum(v) / max(sum(m), 1) * statistics.mean(m[-5:])
        act = S.val(today[0][2], e)
        if act == ln: continue
        rows.append(dict(day=day, player=pl, stat=st, line=ln, proj=proj, edge=proj / ln - 1 if ln else 0, act=act, win=int(act > ln),
                         so=sum(x > ln for x in v) / len(v), l10=sum(x > ln for x in v[-10:]) / len(v[-10:])))
    days = sorted({r["day"] for r in rows}); mid = days[len(days) // 2]
    print("NBA DEMON lines graded: %d (every rung), %s -> %s, pushes dropped" % (len(rows), days[0], days[-1]))
    f = lambda X: "%5d-%-5d %5.1f%%" % (sum(r["win"] for r in X), len(X) - sum(r["win"] for r in X), 100 * sum(r["win"] for r in X) / len(X)) if X else "-"
    print("  ALL demons                         %s" % f(rows))
    print("\nby how far OUR PROJECTION is above the demon line:")
    for lo, hi, lab in ((-9, -.10, "proj 10%+ BELOW line"), (-.10, 0, "proj 0-10% below"), (0, .10, "proj 0-10% ABOVE"),
                        (.10, .20, "proj 10-20% above"), (.20, 9, "proj 20%+ above")):
        X = [r for r in rows if lo <= r["edge"] < hi]
        a = [r for r in X if r["day"] < mid]; b = [r for r in X if r["day"] >= mid]
        print("  %-26s %s   halves %s | %s" % (lab, f(X), f(a)[-6:], f(b)[-6:]))
    X = [r for r in rows if r["edge"] >= .10 and r["so"] >= .5 and r["l10"] >= .5]
    print("  proj 10%%+ above AND he cleared it in half his games (season + L10): %s" % f(X))
    # best 2 per day (one per player), ranked by projection edge -> 2-pick
    print("\nBEST 2 DEMONS A DAY (highest projection edge, different players) as a 2-pick:")
    for name, pool in (("proj edge only", rows), ("proj 10%+ AND cleared in half his games", X)):
        w = n = 0; hitdays = []
        for d in days:
            P = sorted([r for r in pool if r["day"] == d], key=lambda r: -r["edge"]); top, seen = [], set()
            for r in P:
                if r["player"] in seen: continue
                seen.add(r["player"]); top.append(r)
                if len(top) == 2: break
            if len(top) < 2: continue
            n += 1; hit = top[0]["win"] and top[1]["win"]; w += hit
            if hit: hitdays.append("%s %s %s o%g (%g) + %s %s o%g (%g)" % (d, top[0]["player"], top[0]["stat"], top[0]["line"], top[0]["act"],
                                                                           top[1]["player"], top[1]["stat"], top[1]["line"], top[1]["act"]))
        print("  %-42s %d-%d  -> needs %.1fx to break even" % (name, w, n - w, n / w if w else float("inf")))
        for h in hitdays[-6:]: print("      HIT " + h)


if __name__ == "__main__":
    main()
