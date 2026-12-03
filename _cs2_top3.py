"""CS2 TOP-3 LOWERS, every day, PAPER (12/2, user: "always, do it everyday").
The one CS2 rule with a record: each night's top 3 LOWERS by model edge, on PrizePicks lines, one per player and one per match
(11/17: 106-62 63.1% all-time; cooled to 19-21 on 11/09-11/23 -> money paused; 11-5 on 11/24-11/30). Back to money only after a FRESH
2-week window at 57.7%+ (the 2-pick break-even) -- earliest ~12/8.
    python _cs2_top3.py            # today's top 3 from cs2_paper.jsonl (run after `_cs2_live.py card`) -> cs2_top3_paper.jsonl
    python _cs2_top3.py record     # forward record of the logged picks + the window check
"""
import sys, json, os, datetime, collections

CT = __import__("zoneinfo").ZoneInfo("America/Chicago")
PAPER, LOG = "cs2_paper.jsonl", "cs2_top3_paper.jsonl"
WINDOW_START = "2026-11-24"


def rows():
    R = [json.loads(l) for l in open(PAPER, encoding="utf-8") if l.strip()]
    d = {}
    for r in R:
        if r.get("stat") and not r.get("superseded") and not r.get("bug") and not r.get("suspect"):
            d[(r.get("match_id"), r.get("pid"), r["stat"], r["side"])] = r          # latest row per leg
    return list(d.values())


def day(r):
    s = r.get("start") or r["ts"]
    return datetime.datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(CT).date().isoformat()


def top3(X):
    X = sorted([r for r in X if r["side"] == "lower" and r.get("edge") is not None and r.get("pp_line") is not None
                and r["edge"] < .25], key=lambda r: -r["edge"])           # >25% edge = bug signal, skipped
    pick, pl, ms = [], set(), set()
    for r in X:
        if r["player"] in pl or r.get("match_id") in ms:
            continue
        pl.add(r["player"]); ms.add(r.get("match_id")); pick.append(r)
        if len(pick) == 3:
            break
    return pick


def today():
    d = datetime.datetime.now(CT).date().isoformat()
    P = top3([r for r in rows() if day(r) == d and not r.get("result")])
    done = set()
    if os.path.exists(LOG):
        done = {(x["day"], x["match_id"], x["pid"], x["stat"]) for x in map(json.loads, open(LOG, encoding="utf-8"))}
    print("CS2 TOP-3 LOWERS %s (PAPER until the fresh window clears 57.7%%):" % d)
    with open(LOG, "a", encoding="utf-8") as f:
        for i, r in enumerate(P, 1):
            print("  %d. %-14s %-28s LOWER %s (PP)  edge %+.1f%%  model %.0f%%  %s  %s" % (i, r["player"], r["stat"], r["pp_line"], 100 * r["edge"],
                                                                                         100 * r["model_p"], r["match"], r.get("start_ct", "")))
            k = (d, r.get("match_id"), r.get("pid"), r["stat"])
            if k not in done:
                f.write(json.dumps(dict(day=d, rank=i, match_id=r.get("match_id"), match=r["match"], pid=r.get("pid"), player=r["player"],
                                        stat=r["stat"], line=r["pp_line"], side="lower", edge=r["edge"], model_p=r["model_p"])) + "\n")
    if not P:
        print("  none (no CS2 lowers on PP today)")
    record()


def record():
    """graded from cs2_paper results: the same top-3 rule, every day since the window start (independent of when this ran)"""
    by = collections.defaultdict(list)
    for r in rows():
        if r.get("result") in ("W", "L") and day(r) >= WINDOW_START:
            by[day(r)].append(r)
    w = n = s2w = s2 = 0
    for d in sorted(by):
        P = top3(by[d])
        w += sum(r["result"] == "W" for r in P); n += len(P)
        if len(P) >= 2:
            s2 += 1; s2w += P[0]["result"] == "W" and P[1]["result"] == "W"
    days = len(by)
    print("\nFRESH WINDOW since %s: top-3 lowers %d-%d (%.1f%%) over %d days | top-2 as 2-picks %d-%d" %
          (WINDOW_START, w, n - w, 100 * w / max(n, 1), days, s2w, s2 - s2w))
    ok = days >= 14 and n and w / n >= .577
    print("  money bar: 14+ days AND 57.7%%+ -> %s" % ("CLEARED -- propose at the Monday review" if ok else "not yet (%d/14 days)" % days))


def clean():
    """grade cs2_clean_paper.jsonl (10-gate CLEAN CS2 legs, paper) from cs2_paper results"""
    res = {(r.get("match_id"), r.get("pid"), r["stat"]): r.get("result") for r in rows() if r["side"] == "lower"}
    w = l = 0
    for x in map(json.loads, open("cs2_clean_paper.jsonl", encoding="utf-8")):
        g = res.get((x["match_id"], x["pid"], x["stat"]))
        w += g == "W"; l += g == "L"
        print("  %s %-10s %-26s U%-5s %s" % (x["day"], x["player"], x["stat"], x["line"], g or "pending"))
    print("CS2 10-gate CLEAN (paper): %d-%d" % (w, l))


if __name__ == "__main__":
    {"record": record, "clean": clean}.get(sys.argv[1] if sys.argv[1:] else "", today)()
