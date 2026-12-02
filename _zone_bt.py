"""SHOT-ZONE MATCHUP BACKTEST (12/2, user sent a prop app's "shot zones vs opponent rank" screen: "damn look at this in depth shi").
Question: does "where he scores x what this defense allows there" predict PP props beyond what we already use (gate 7 position defense)?

Built from OUR play-by-play (nba_pbp.db: every shot with zone + nba_events free throws), strictly AS-OF each day (games before it only):
  player profile : share of his points from RIM (rim/dunk/lob/putback), SHORT (floater/hook), MID, THREE, FT -- season to date
  team defense   : points ALLOWED per game in each zone, / league average  (1.10 = allows 10% more there)
  MATCH score    : sum over zones of his share x (opp factor - 1)       -> + = the defense is weak where he scores
  zone score     : one zone for zone stats (3PM/3PA -> three; 2PA/2PM -> rim+short+mid; FTM/FTA -> FT)
Graded on PP closing standard lines (edge_rows_wide.json), pushes dropped. Found on 1st half of days, must hold on the 2nd. Bar 57.7%.
    python _zone_bt.py
"""
import json, sqlite3, collections, statistics, math, re, datetime

BE = .577
norm = lambda s: re.sub(r"[^a-z]", "", (s or "").lower())
ZONE = {"rim": "RIM", "dunk": "RIM", "lob dunk": "RIM", "lob layup": "RIM", "putback": "RIM", "floater": "SHORT", "hook": "SHORT",
        "mid": "MID", "three": "THREE"}
ZS = ("RIM", "SHORT", "MID", "THREE", "FT")
STATZ = {"3-PT Made": ("THREE",), "3-PT Attempted": ("THREE",), "Two Pointers Made": ("RIM", "SHORT", "MID"),
         "Two Pointers Attempted": ("RIM", "SHORT", "MID"), "Free Throws Made": ("FT",), "Free Throws Attempted": ("FT",)}
POINTS = {"Points", "Pts+Rebs+Asts", "Pts+Asts", "Pts+Rebs", "FG Made", "FG Attempted"}


def load():
    c = sqlite3.connect("nba_pbp.db")
    games = {}                                     # game_id -> date
    P = collections.defaultdict(list)              # player -> [(date, {zone: pts})]
    T = collections.defaultdict(list)              # defending team -> [(date, game, {zone: pts allowed})]
    pg = collections.defaultdict(lambda: collections.defaultdict(float)); tg = collections.defaultdict(lambda: collections.defaultdict(float))
    meta = {}
    for gid, d, pl, tm, opp, cls, made, pts in c.execute("select game_id, date, player, team, opp, cls, made, pts from nba_shots where season='2026-27' and date>='2026-10-20'"):
        z = ZONE.get(cls)
        if not z: continue
        v = pts if made else 0
        pg[(gid, norm(pl))][z] += v; tg[(gid, opp)][z] += v
        meta[(gid, norm(pl))] = d; meta[(gid, opp)] = d
    for gid, d, pl, tm in c.execute("select e.game_id, e.date, e.player, e.team from nba_events e where e.kind='ft_made' and e.date>='2026-10-20'"):
        pg[(gid, norm(pl))]["FT"] += 1
        meta[(gid, norm(pl))] = d
        tg[(gid, "?" + tm)]["FT"] += 1                     # FT allowed: credited to the opponent below
        meta[(gid, "?" + tm)] = d
    # opponent of each team in each game (from shots)
    opp_of = {}
    for gid, tm, opp in c.execute("select distinct game_id, team, opp from nba_shots where season='2026-27'"):
        opp_of[(gid, tm)] = opp
    for (gid, k), z in list(tg.items()):
        if k.startswith("?"):
            o = opp_of.get((gid, k[1:]))
            if o:
                tg[(gid, o)]["FT"] += z["FT"]; meta[(gid, o)] = meta[(gid, k)]
            del tg[(gid, k)]
    for (gid, p), z in pg.items():
        P[p].append((meta[(gid, p)][:10], z))
    for (gid, t), z in tg.items():
        T[t].append((meta[(gid, t)][:10], z))
    return P, T


def asof(P, T, day):
    """-> (player share fn, team factor fn) using games strictly before `day`"""
    tot = collections.defaultdict(float); n = 0; tf = {}
    for t, gs in T.items():
        g = [z for d, z in gs if d < day]
        if len(g) < 5: continue
        tf[t] = {k: sum(z.get(k, 0) for z in g) / len(g) for k in ZS}
        for k in ZS: tot[k] += tf[t][k]
        n += 1
    lg = {k: tot[k] / n for k in ZS} if n else None
    fac = {t: {k: (v[k] / lg[k] if lg[k] else 1) for k in ZS} for t, v in tf.items()} if lg else {}

    def share(p):
        g = [z for d, z in P.get(p, []) if d < day]
        if len(g) < 5: return None
        s = {k: sum(z.get(k, 0) for z in g) for k in ZS}; S = sum(s.values())
        return {k: s[k] / S for k in ZS} if S else None
    return share, fac


def wr(X, side):
    return sum(r["over"] if side == "over" else 1 - r["over"] for r in X)


def line(lbl, A, side, mid):
    a = [r for r in A if r["day"] < mid]; b = [r for r in A if r["day"] >= mid]
    if len(a) < 15 or len(b) < 15:
        return None
    w = wr(A, side); pa, pb = wr(a, side) / len(a), wr(b, side) / len(b)
    z = (w / len(A) - .5) / math.sqrt(.25 / len(A))
    flag = "HOLDS" if pa >= BE and pb >= BE else ""
    print("  %-46s %-5s %4d-%-4d %5.1f%%   halves %5.1f / %5.1f   z %+5.2f  %s" % (lbl, side, w, len(A) - w, 100 * w / len(A), 100 * pa, 100 * pb, z, flag))
    return flag


if __name__ == "__main__":
    P, T = load()
    R = [r for r in json.load(open("edge_rows_wide.json")) if r["sp"] == "nba" and (r["stat"] in POINTS or r["stat"] in STATZ)]
    OPP = {(d[:10], norm(p)): o for d, p, o in sqlite3.connect("sports.db").execute("select date, player, opp from nba_box where date>='2026-10-20'")}
    cache = {}; rows = []
    for r in R:
        r["opp"] = OPP.get((r["day"], norm(r["player"])))
        if r["day"] not in cache:
            cache[r["day"]] = asof(P, T, r["day"])
        share, fac = cache[r["day"]]
        sh = share(norm(r["player"])); f = fac.get(r["opp"])
        if not sh or not f:
            continue
        if r["stat"] in STATZ:
            zs = STATZ[r["stat"]]; w = sum(sh[k] for k in zs) or 1
            sc = sum(sh[k] * (f[k] - 1) for k in zs) / w
        else:
            sc = sum(sh[k] * (f[k] - 1) for k in ZS)
        rows.append(dict(r, zone=sc))
    days = sorted({r["day"] for r in rows}); mid = days[len(days) // 2]
    print("shot-zone matchup vs PP closing lines %s -> %s: %d legs graded; halves split %s; bar %.1f%%" % (days[0], days[-1], len(rows), mid, 100 * BE))
    held = 0
    for grp, test in (("POINTS + combos + FGM/FGA", lambda r: r["stat"] in POINTS), ("3PM / 3PA vs three defense", lambda r: r["stat"] in ("3-PT Made", "3-PT Attempted")),
                      ("2PM / 2PA vs inside defense", lambda r: r["stat"] in ("Two Pointers Made", "Two Pointers Attempted")),
                      ("FTM / FTA vs FT allowed", lambda r: r["stat"] in ("Free Throws Made", "Free Throws Attempted"))):
        X = sorted([r for r in rows if test(r)], key=lambda r: r["zone"])
        if len(X) < 100: continue
        q = len(X) // 5
        lo, hi = X[:q], X[-q:]
        print("\n%s  (n=%d; weakest-D fifth score >= %+.3f, toughest fifth <= %+.3f)" % (grp, len(X), hi[0]["zone"], lo[-1]["zone"]))
        print("  base over rate %.1f%%" % (100 * wr(X, "over") / len(X)))
        for lbl, A, side in (("weak D where he scores (top fifth) -> OVER", hi, "over"), ("tough D where he scores (bottom fifth) -> UNDER", lo, "under")):
            held += line(lbl, A, side, mid) == "HOLDS"
            # does it add anything beyond gate 7 (position defense)? same legs, split by whether gate-7 defense already agreed
            ag = [r for r in A if r.get("defn") is not None and ((r["defn"] >= .05) if side == "over" else (r["defn"] <= -.05))]
            nag = [r for r in A if r.get("defn") is not None and not ((r["defn"] >= .05) if side == "over" else (r["defn"] <= -.05))]
            line("   ...and gate-7 defense ALSO agrees", ag, side, mid)
            line("   ...gate-7 defense does NOT agree (new info)", nag, side, mid)
        sx = [r["zone"] for r in X]; sy = [r["over"] for r in X]
        mx, my = statistics.mean(sx), statistics.mean(sy)
        cov = sum((a - mx) * (b - my) for a, b in zip(sx, sy)); vx = sum((a - mx) ** 2 for a in sx); vy = sum((b - my) ** 2 for b in sy)
        rr = cov / math.sqrt(vx * vy) if vx and vy else 0
        print("  correlation score vs over: r = %+.3f  (t %+.2f)" % (rr, rr * math.sqrt((len(X) - 2) / max(1 - rr * rr, 1e-9))))
    print("\n%d rules held both halves" % held)
