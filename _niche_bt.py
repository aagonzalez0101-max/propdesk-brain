"""NICHE NBA PROP BACKTEST (12/2, user: "backtest the fg attempts, 3pt attempts, 2pt attempts, dunks ... all the niche ones bc we need
more data to use and make slips").

Every archived PP CLOSING standard line 10/20 -> yesterday for the niche NBA stats, graded vs the box (pushes dropped):
  box stats  -> edge_rows_wide.json  (WIDE=1 python _edge_research.py build)
  Dunks      -> built here from lines.db + sports.db nba_qtr (play-by-play dunks)
Features are AS-OF the day (season / L10 hit rate at that line, median vs line, minutes trend, PP line move, rest, defense).
A rule counts only if it is FOUND on the first half of the days and HOLDS on the second half. Bar: 57.7% (2-pick power 3x).
No sharp market exists for these stats, so there is no VALUE gate here -- the measured rate IS the value.

    python _niche_bt.py            # report
    python _niche_bt.py dunks      # rebuild the dunk rows only (niche_dunk_rows.json)
"""
import sys, os, json, sqlite3, datetime, collections, statistics, math, re

CT = __import__("zoneinfo").ZoneInfo("America/Chicago")
NICHE = ["FG Attempted", "FG Made", "Two Pointers Attempted", "Two Pointers Made", "3-PT Attempted", "Free Throws Attempted",
         "Free Throws Made", "Offensive Rebounds", "Defensive Rebounds", "Blocked Shots", "Steals", "Blks+Stls", "Turnovers",
         "Personal Fouls", "Fantasy Score", "Dunks"]
BE = 0.577
norm = lambda s: re.sub(r"[^a-z]", "", (s or "").lower())


def dunk_rows():
    L = sqlite3.connect("lines.db"); c = sqlite3.connect("sports.db")
    lines = {}
    for pl, st, ln, start, fs, ls in L.execute("select player, stat, line, start, first_seen, last_seen from pp where league=7 and kind='standard' and stat='Dunks'"):
        day = datetime.datetime.fromisoformat(start).astimezone(CT).date().isoformat()
        o = lines.setdefault((day, norm(pl)), dict(pl=pl, open=(fs or "~", ln), close=(ls or "", ln)))
        if (fs or "~") < o["open"][0]: o["open"] = (fs, ln)
        if (ls or "") > o["close"][0]: o["close"] = (ls, ln)
    G = collections.defaultdict(list)          # player -> [(date, dunks, min)]
    q = """select g.date, b.player, b.min, coalesce(d.dk,0) from nba_box b join nba_games g using(game_id)
           left join (select game_id, player_id, sum(dunks) dk from nba_qtr group by 1,2) d on d.game_id=b.game_id and d.player_id=b.player_id
           where g.season='2026-27' and g.stype='regular' and b.min>0 order by g.date"""
    for d, p, mn, dk in c.execute(q):
        G[norm(p)].append((d[:10], dk, mn))
    rows = []
    for (day, k), o in lines.items():
        gs = G.get(k, [])
        today = [g for g in gs if g[0] == day]
        prior = [g for g in gs if g[0] < day]
        if not today or len(prior) < 5:
            continue
        ln = o["close"][1]; act = today[0][1]
        if act == ln:
            continue
        v = [g[1] for g in prior]; m = [g[2] for g in prior]
        rows.append(dict(sp="nba", day=day, player=o["pl"], stat="Dunks", line=ln, act=act, over=int(act > ln),
                         so=sum(x > ln for x in v) / len(v), l10o=sum(x > ln for x in v[-10:]) / len(v[-10:]),
                         med_rel=(statistics.median(v) - ln) / max(ln, 1), min5=statistics.mean(m[-5:]),
                         min_tr=statistics.mean(m[-3:]) / statistics.mean(m), move=ln - o["open"][1],
                         rest=(datetime.date.fromisoformat(day) - datetime.date.fromisoformat(prior[-1][0])).days, defn=None, n=len(v)))
    json.dump(rows, open("niche_dunk_rows.json", "w"))
    print("dunk rows:", len(rows))
    return rows


# rule = (name, side, test)   -- every test is known before tip
def RULES(side):
    s = 1 if side == "over" else -1
    hit = (lambda r: r["so"]) if side == "over" else (lambda r: 1 - r["so"])
    l10 = (lambda r: r["l10o"]) if side == "over" else (lambda r: 1 - r["l10o"])
    return [
        ("ALL", lambda r: True),
        ("season 60%+", lambda r: hit(r) >= .6),
        ("season 70%+", lambda r: hit(r) >= .7),
        ("L10 7+/10", lambda r: l10(r) >= .7),
        ("FORM (season 60 + L10 6)", lambda r: hit(r) >= .6 and l10(r) >= .6),
        ("FORM strict (season 70 + L10 7)", lambda r: hit(r) >= .7 and l10(r) >= .7),
        ("median 15%+ our side", lambda r: s * r["med_rel"] >= .15),
        ("median 25%+ our side", lambda r: s * r["med_rel"] >= .25),
        ("FORM + median 15%", lambda r: hit(r) >= .6 and l10(r) >= .6 and s * r["med_rel"] >= .15),
        ("minutes moving our way 10%+", lambda r: (r["min_tr"] >= 1.1) if side == "over" else (r["min_tr"] <= .9)),
        ("PP moved line EASIER for our side", lambda r: (r["move"] < 0) if side == "over" else (r["move"] > 0)),
        ("PP moved line HARDER for our side", lambda r: (r["move"] > 0) if side == "over" else (r["move"] < 0)),
        ("back-to-back", lambda r: r["rest"] == 1),
        ("defense 5%+ our way", lambda r: r.get("defn") is not None and s * r["defn"] >= .05),
        ("FORM + line moved easier",lambda r: hit(r) >= .6 and l10(r) >= .6 and ((r["move"] < 0) if side == "over" else (r["move"] > 0))),
        ("starter 28+ min", lambda r: r["min5"] >= 28),
        ("bench <20 min", lambda r: r["min5"] < 20),
    ]


def wins(X, side):
    return sum(r["over"] if side == "over" else 1 - r["over"] for r in X)


def z(w, n, p0=.5):
    return (w / n - p0) / math.sqrt(p0 * (1 - p0) / n) if n else 0


def report(rows):
    days = sorted({r["day"] for r in rows}); mid = days[len(days) // 2]
    print("niche NBA standard closing lines %s -> %s, %d graded legs (pushes dropped); halves split at %s; bar %.1f%%\n"
          % (days[0], days[-1], len(rows), mid, 100 * BE))
    keep = []
    print("%-24s %5s  %-15s %-15s" % ("BASE RATE", "n", "OVER", "UNDER"))
    for st in NICHE:
        X = [r for r in rows if r["stat"] == st]
        if not X: continue
        w = wins(X, "over")
        print("%-24s %5d  %5.1f%%          %5.1f%%   avg line %.1f" % (st, len(X), 100 * w / len(X), 100 - 100 * w / len(X), statistics.mean(r["line"] for r in X)))
    print("\nRULES THAT HOLD (n>=20 each half, BOTH halves >= %.1f%%), per stat:" % (100 * BE))
    print("%-24s %-5s %-34s %-17s %-17s %-17s %6s" % ("stat", "side", "rule", "found (1st half)", "held (2nd half)", "all", "z vs 50"))
    for st in NICHE + ["ALL NICHE"]:
        X = rows if st == "ALL NICHE" else [r for r in rows if r["stat"] == st]
        for side in ("over", "under"):
            for name, f in RULES(side):
                A = [r for r in X if f(r)]
                a = [r for r in A if r["day"] < mid]; b = [r for r in A if r["day"] >= mid]
                if len(a) < 20 or len(b) < 20: continue
                pa, pb = wins(a, side) / len(a), wins(b, side) / len(b)
                if pa >= BE and pb >= BE:
                    w = wins(A, side)
                    keep.append((st, side, name, len(A), w / len(A), z(w, len(A)), z(w, len(A), BE)))
                    print("%-24s %-5s %-34s %3d-%-3d %5.1f%%   %3d-%-3d %5.1f%%   %3d-%-3d %5.1f%%  %+5.2f"
                          % (st, side, name, wins(a, side), len(a) - wins(a, side), 100 * pa, wins(b, side), len(b) - wins(b, side), 100 * pb,
                             w, len(A) - w, 100 * w / len(A), z(w, len(A))))
    print("\nz vs 50 >= 2 = real vs a coin; the 2-pick needs %.1f%% -- 'z vs bar' (below) >= 1.5 is the bar to go live" % (100 * BE))
    for k in sorted(keep, key=lambda x: -x[6])[:15]:
        print("  %-22s %-5s %-34s n=%4d  %5.1f%%  z50 %+5.2f  zbar %+5.2f" % (k[:4] + (100 * k[4],) + k[5:]))
    return keep


def luck(rows, reps=20):
    """same rule search on outcomes shuffled WITHIN each stat (base rates kept) -> how many 'rules' pass on noise"""
    import random, io, contextlib
    rnd = random.Random(7); cnt = []
    by = collections.defaultdict(list)
    for r in rows: by[r["stat"]].append(r)
    for _ in range(reps):
        R = []
        for st, X in by.items():
            o = [r["over"] for r in X]; rnd.shuffle(o)
            R += [dict(r, over=v) for r, v in zip(X, o)]
        with contextlib.redirect_stdout(io.StringIO()):
            cnt.append(len(report(R)))
    return statistics.mean(cnt), max(cnt)


def grade(log="probation_niche.jsonl"):
    """settle the forward PROBATION hits (_check.py --probation nba) vs the box; record per rule, and for legs with every other gate passing"""
    import _stack as S
    c = sqlite3.connect("sports.db"); ST = S.stats_for("nba")
    box = {}
    for d, p, *v in c.execute("select b.date, b.player, " + ",".join("b." + k for k in S.COLS) + " from nba_box b where b.min>0 and b.date>='2026-12-01'"):
        box[(d[:10], S.nn(p))] = dict(zip(S.COLS, [x or 0 for x in v]))
    R = [json.loads(l) for l in open(log, encoding="utf-8")]
    agg = collections.defaultdict(lambda: [0, 0])
    for r in R:
        s = box.get((r["day"], S.nn(r["player"])))
        if s is None or r["stat"] not in ST:
            continue
        a = S.val(s, ST[r["stat"]])
        if a == r["line"]:
            continue
        w = (a > r["line"]) == (r["side"] == "over")
        for k in (r["rule"].split(" -- ")[0], "ALL", "ALL, other gates clean" if not r["other_fails"] else None):
            if k:
                agg[k][0] += w; agg[k][1] += 1
    print("PROBATION forward record (pushes and unplayed dropped; bar 57.7%):")
    for k, (w, n) in sorted(agg.items()):
        print("  %-75s %3d-%-3d %5.1f%%" % (k[:75], w, n - w, 100 * w / n))


if __name__ == "__main__":
    if sys.argv[1:2] == ["grade"]:
        grade(); sys.exit()
    if sys.argv[1:2] == ["dunks"] or not os.path.exists("niche_dunk_rows.json"):
        dunk_rows()
    W = [r for r in json.load(open("edge_rows_wide.json")) if r["sp"] == "nba" and r["stat"] in NICHE]
    D = json.load(open("niche_dunk_rows.json"))
    k = report(W + D)
    m, mx = luck(W + D)
    print("\nLUCK CHECK: %d rules passed; shuffled outcomes pass %.1f on average (max %d of 20 runs)" % (len(k), m, mx))
