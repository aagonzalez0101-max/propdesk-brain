"""ZONE-RANK MATCHUP, plain version (12/2, user: "dont make it a percentage ... bottom 5 defense, he scores top 2 of his shots like this,
they are so shit, the person matched against him is trash hit the over, if not hit the under ... then make a top 2-3 picks and in the
last month did we hit parlays or straights").

Each day, AS-OF (games before it only):
  defense rank per zone  : 1 = gives up the FEWEST points per game there, 30 = the MOST (RIM, SHORT, MID, THREE, FT)
  his top 2 zones        : where most of his points come from
  "guy on him is trash"  : our position defense (gate 7) -- the opponent gives his TYPE 5%+ more than normal. No free defender-
                           matchup data exists, so this is the stand-in.
OVER  levels: 1 = bottom-5 D in his #1 zone; 2 = bottom-5 in BOTH top-2 zones; 3 = level 2 + position D soft
UNDER levels: same with top-5 D (and position D tough)
Graded on PP closing standard lines (pushes dropped). Daily top picks = highest level first, then most games.
    python _zone_rank.py            # backtest + last month straights vs parlays
    python _zone_rank.py tonight    # tonight's PP Points/PRA/P+A lines that fire
"""
import sys, json, sqlite3, collections, datetime, statistics
import _zone_bt as Z

STATS = ("Points", "Pts+Rebs+Asts", "Pts+Asts")
CT = __import__("zoneinfo").ZoneInfo("America/Chicago")


def ranks(fac):
    R = {}
    for z in Z.ZS:
        order = sorted(fac, key=lambda t: fac[t][z])          # fewest allowed first
        for i, t in enumerate(order):
            R.setdefault(t, {})[z] = i + 1
    return R


def call(sh, rk, defn):
    """-> (side, level, text) or None"""
    top = sorted(Z.ZS, key=lambda z: -sh[z])[:2]
    r1, r2 = rk[top[0]], rk[top[1]]
    txt = "%s %d%% (D rank %d), %s %d%% (D rank %d)" % (top[0], 100 * sh[top[0]], r1, top[1], 100 * sh[top[1]], r2)
    for side, bad in (("over", lambda r: r >= 26), ("under", lambda r: r <= 5)):
        if bad(r1):
            lvl = 1
            if bad(r2):
                lvl = 2
                if defn is not None and ((defn >= .05) if side == "over" else (defn <= -.05)):
                    lvl = 3
            return side, lvl, txt
    return None


def backtest():
    P, T = Z.load()
    OPP = {(d[:10], Z.norm(p)): o for d, p, o in sqlite3.connect("sports.db").execute("select date, player, opp from nba_box where date>='2026-10-20'")}
    R = [r for r in json.load(open("edge_rows_wide.json")) if r["sp"] == "nba" and r["stat"] in STATS]
    cache = {}; picks = []
    for r in R:
        d = r["day"]
        if d not in cache:
            share, fac = Z.asof(P, T, d); cache[d] = (share, ranks(fac))
        share, RK = cache[d]
        sh = share(Z.norm(r["player"])); o = OPP.get((d, Z.norm(r["player"])))
        if not sh or o not in RK:
            continue
        c = call(sh, RK[o], r.get("defn"))
        if c:
            side, lvl, txt = c
            picks.append(dict(day=d, player=r["player"], stat=r["stat"], line=r["line"], side=side, lvl=lvl, why=txt,
                              win=r["over"] if side == "over" else 1 - r["over"], act=r["act"]))
    days = sorted({p["day"] for p in picks}); mid = days[len(days) // 2]
    print("ZONE-RANK calls on PP closing lines (Points / PRA / P+A), %s -> %s. Break-even: 2-pick 57.7%%, straight at -110 52.4%%\n" % (days[0], days[-1]))
    print("%-6s %-22s %-14s %-14s %-14s" % ("side", "level", "record", "1st half", "2nd half"))
    for side in ("over", "under"):
        for lvl, name in ((1, "1: bottom/top-5 #1 zone"), (2, "2: both top-2 zones"), (3, "3: + position D")):
            A = [p for p in picks if p["side"] == side and p["lvl"] >= lvl]
            if not A: continue
            a = [p for p in A if p["day"] < mid]; b = [p for p in A if p["day"] >= mid]
            f = lambda X: "%d-%d %.1f%%" % (sum(p["win"] for p in X), len(X) - sum(p["win"] for p in X), 100 * sum(p["win"] for p in X) / len(X)) if X else "-"
            print("%-6s %-22s %-14s %-14s %-14s" % (side, name, f(A), f(a), f(b)))
    # last month: daily top 3 (one per player), highest level first
    print("\nLAST MONTH -- top picks each day (highest level first), one leg per player:")
    start = (datetime.date.fromisoformat(days[-1]) - datetime.timedelta(days=30)).isoformat()
    tot = collections.Counter(); bank = collections.Counter()
    for d in [x for x in days if x >= start]:
        X = sorted([p for p in picks if p["day"] == d], key=lambda p: (-p["lvl"], p["side"] != "under"))
        seen, top = set(), []
        for p in X:
            if p["player"] in seen: continue
            seen.add(p["player"]); top.append(p)
            if len(top) == 3: break
        if not top: continue
        for p in top:
            tot["straights"] += 1; tot["straight W"] += p["win"]; bank["straights $"] += (0.909 if p["win"] else -1)
        if len(top) >= 2:
            w = top[0]["win"] and top[1]["win"]; tot["2-picks"] += 1; tot["2-pick W"] += w; bank["2-pick $"] += (2 if w else -1)
        if len(top) >= 3:
            w = all(p["win"] for p in top); tot["3-picks"] += 1; tot["3-pick W"] += w; bank["3-pick $"] += (5 if w else -1)
    print("  straights (top 3/day, $1 each at -110): %d-%d  %+.2f units  (%.1f%%)" % (tot["straight W"], tot["straights"] - tot["straight W"], bank["straights $"], 100 * tot["straight W"] / max(tot["straights"], 1)))
    print("  2-pick power 3x (top 2/day, $1):        %d-%d  %+.2f units" % (tot["2-pick W"], tot["2-picks"] - tot["2-pick W"], bank["2-pick $"]))
    print("  3-pick power 6x (top 3/day, $1):        %d-%d  %+.2f units" % (tot["3-pick W"], tot["3-picks"] - tot["3-pick W"], bank["3-pick $"]))
    return picks


def tonight():
    import _stack as S
    day = datetime.datetime.now(CT).date().isoformat()
    P, T = Z.load(); share, fac = Z.asof(P, T, day); RK = ranks(fac)
    D = S.Data(day, "nba")
    B = [r for r in S.board(day, "nba") if r["stat"] in STATS]
    out = []
    for r in B:
        sh = share(Z.norm(r["player"])); o = r.get("opp")
        if not sh or o not in RK: continue
        k = S.pkey("nba", r["player"])
        defn = D.dvp(k, S.stats_for("nba")[r["stat"]], o)
        c = call(sh, RK[o], defn)
        if c: out.append((c[1], c[0], r, c[2]))
    out.sort(key=lambda x: (-x[0], x[1] != "under"))
    print("TONIGHT %s -- zone-rank calls (level 3 = strongest):" % day)
    seen = set()
    for lvl, side, r, txt in out:
        if (r["player"], side) in seen: continue
        seen.add((r["player"], side))
        print("  L%d %-5s %-24s %-14s %5.1f  vs %-4s | %s" % (lvl, side.upper(), r["player"], r["stat"], float(r["line"]), r["opp"], txt))


if __name__ == "__main__":
    tonight() if sys.argv[1:2] == ["tonight"] else backtest()
