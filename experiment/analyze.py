"""Aggregate judge-agent verdicts and run logs into results. No correctness is decided here: fit comes only from
the judge agents' verdicts (judge/verdict_N.json), unblinded with judge/key.json.
usage: python experiment/analyze.py RUN_DIR [EXTRA_RUN_DIR:name ...] [--sides=steer_v32,frontier] [--judge=judge_dir]   (same extras as judge_packets.py)"""
import json, pathlib, random, statistics, sys

QWEN_IN, QWEN_OUT = 0.113e-6, 0.85e-6          # OpenRouter price for qwen/qwen3.6-35b-a3b, $/token (2026-12-06)
TRACK_MIN = 3.5                                   # assumed average track length for "per listening hour"


def boot(xs, n=10000, seed=0):
    rng = random.Random(seed)
    if not xs:
        return (float("nan"),) * 3
    m = [statistics.mean(rng.choices(xs, k=len(xs))) for _ in range(n)]
    m.sort()
    return statistics.mean(xs), m[int(0.025 * n)], m[int(0.975 * n)]


def pct(xs, q):
    xs = sorted(xs); return xs[min(len(xs) - 1, int(q * len(xs)))] if xs else float("nan")


def agent_stats(rs):
    msg = [a for r in rs for a in r["agent"] if a["kind"] == "message"]
    rev = [a for r in rs for a in r["agent"] if a["kind"] == "review"]
    first = [r["agent"][0] for r in rs]
    lat = {"first_message_median": round(statistics.median(a["seconds"] for a in first), 2),
           "first_message_p90": round(pct([a["seconds"] for a in first], 0.9), 2),
           "all_messages_median": round(statistics.median(a["seconds"] for a in msg), 2),
           "review_median": round(statistics.median(a["seconds"] for a in rev), 2),
           "review_p90": round(pct([a["seconds"] for a in rev], 0.9), 2),
           "reviews_with_no_change": round(sum(not any(c["tool"] in ("remove_from_queue", "add_to_queue")
                                           for c in a["tool_calls"]) for a in rev) / len(rev), 2)}
    tin = sum(a["tokens"]["prompt"] for a in msg + rev); tout = sum(a["tokens"]["completion"] for a in msg + rev)
    hours = len(rs) * 16 * TRACK_MIN / 60
    tools = {}
    for a in msg + rev:
        for c in a["tool_calls"]:
            tools[c["tool"]] = tools.get(c["tool"], 0) + 1
    reported = [a.get("cost_usd") for a in msg + rev if a.get("cost_usd") is not None]
    cost = {"tokens_per_listening_hour": round((tin + tout) / hours),
            "usd_per_listening_hour_reported": round(sum(reported) / hours, 4) if reported else None,
            "usd_per_listening_hour_at_openrouter_price": round((tin * QWEN_IN + tout * QWEN_OUT) / hours, 4),
            "agent_steps_per_turn_mean": round(statistics.mean(a["steps"] for a in msg + rev), 2),
            "tool_calls_per_run": {k: round(v / len(rs), 1) for k, v in sorted(tools.items(), key=lambda x: -x[1])}}
    return lat, cost


def main(run_dir, extras=(), only=None, judge="judge"):
    run = pathlib.Path(run_dir)
    key = json.load(open(run / judge / "key.json"))
    combos = {json.loads(l)["order"]: json.loads(l) for l in open(run / "combos.jsonl")}
    recs = {}
    for l in open(run / "results.jsonl"):
        r = json.loads(l); recs[(r["order"], r["side"])] = r
    for ex in extras:
        d, name = ex.split(":")
        for l in open(pathlib.Path(d) / "results.jsonl"):
            r = json.loads(l)
            if r["side"] in ("steer", "frontier") and r["tracks"]:
                recs[(r["order"], name)] = r
    steers = ["steer"] + [e.split(":")[1] for e in extras]
    if only:                                    # e.g. leave out a side that was not judged
        steers = [x for x in steers if x in only]
    sides = ["reference", "native"] + steers
    fit = {}            # (order, side) -> list of bools
    raw = {}            # (order, side) -> verdicts in played order, one per track (for per-position measures)
    agree = {s: [0, 0] for s in sides[1:]}
    missing = []
    for o in sorted(combos):
        vf = run / judge / f"verdict_{o}.json"
        if not vf.exists():
            missing.append(o); continue
        v = json.load(open(vf))["verdicts"]
        for lab, side in key[str(o)].items():
            verd = [bool(x["fits"]) for x in v.get(lab, [])]
            raw[(o, side)] = verd
            tracks = combos[o]["reference"] if side == "reference" else recs.get((o, side), {}).get("tracks", [])
            # drop back-to-back duplicates of the same track (a logging artifact when a skip lands late)
            fit[(o, side)] = [f for i, f in enumerate(verd)
                              if not (i > 0 and i < len(tracks) and tracks[i]["videoId"] == tracks[i - 1]["videoId"])]
            if side in agree and (o, side) in recs:
                for t, j in zip(recs[(o, side)]["tracks"], fit[(o, side)]):
                    agree[side][0] += (t["listener_fits"] == j); agree[side][1] += 1
    orders = sorted(o for o in combos if all((o, s) in fit for s in sides))
    rate = {s: [statistics.mean(fit[(o, s)]) for o in orders] for s in sides}
    out = {"combinations_scored": len(orders), "missing_verdicts": missing}
    for s in rate:
        m, lo, hi = boot(rate[s]); out[f"fit_{s}"] = [round(m, 3), round(lo, 3), round(hi, 3)]
    pairs = [(x, "native") for x in steers] + [(x, "reference") for x in steers] + [("native", "reference")]
    pairs += [(a, b) for i, a in enumerate(steers) for b in steers[:i]]     # each Steer/frontier side vs the earlier ones
    for a, b in pairs:
        d = [x - y for x, y in zip(rate[a], rate[b])]
        m, lo, hi = boot(d); out[f"diff_{a}_minus_{b}"] = [round(m, 3), round(lo, 3), round(hi, 3)]
        out[f"wins_{a}_vs_{b}"] = f"{sum(x > 0 for x in d)} better, {sum(x == 0 for x in d)} tied, {sum(x < 0 for x in d)} worse"
    # effort
    for s in sides[1:]:
        rs = [recs[(o, s)] for o in orders]
        out[f"effort_{s}"] = {"taps_mean": round(statistics.mean(r["taps"] for r in rs), 2),
                              "messages_mean": round(statistics.mean(r["messages"] for r in rs), 2),
                              "followups_mean": round(statistics.mean(r["followups"] for r in rs), 2),
                              "runs_with_no_followup": sum(r["followups"] == 0 for r in rs)}
    for s in steers:
        out[f"latency_s_{s}"], out[f"cost_{s}"] = agent_stats([recs[(o, s)] for o in orders])
    # runs where requests expire (run3.py): fit while Steer's window is open vs. after it hands back to YouTube's radio
    for s in steers:
        rs = {o: recs[(o, s)] for o in orders}
        if not any("phase" in t for r in rs.values() for t in r["tracks"]):
            continue
        cols = [s] + [x for x in sides if x != s]           # the other sides are scored at the same track positions
        rows = {"steering": [], "handoff": []}              # per run: {"template", side: fit, "src": {...}}
        for o, r in rs.items():
            for phase in rows:
                pos = [i for i, t in enumerate(r["tracks"]) if t.get("phase") == phase]
                if not pos:
                    continue
                row = {"order": o, "template": combos[o]["template"], "tracks": len(pos)}
                for x in cols:
                    v = raw.get((o, x), [])
                    got = [v[i] for i in pos if i < len(v)]
                    row[x] = statistics.mean(got) if got else None
                row["src"] = {k: statistics.mean(r["tracks"][i].get("source") == k for i in pos) for k in ("radio", "steer", "reseed")}
                rows[phase].append(row)
        d = {"runs": len(rs), "runs_that_handed_off": len(rows["handoff"]),
             "handoffs_per_run": round(statistics.mean(r.get("handoffs", 0) for r in rs.values()), 2)}
        for phase, name in (("steering", "while_steering"), ("handoff", "after_handoff")):
            R_ = rows[phase]
            for x in cols:
                ok = [w for w in R_ if w[x] is not None and w[s] is not None]
                m, lo, hi = boot([w[x] for w in ok]); d[f"fit_{name}_{x}"] = [round(m, 3), round(lo, 3), round(hi, 3), len(ok)]
                if x != s:
                    m, lo, hi = boot([w[s] - w[x] for w in ok]); d[f"diff_{name}_{s}_minus_{x}"] = [round(m, 3), round(lo, 3), round(hi, 3)]
                    d[f"wins_{name}_{s}_vs_{x}"] = f"{sum(w[s] > w[x] for w in ok)} better, {sum(w[s] == w[x] for w in ok)} tied, {sum(w[s] < w[x] for w in ok)} worse"
            if R_:
                d[f"played_from_{name}"] = {k: round(statistics.mean(w["src"][k] for w in R_), 2) for k in ("radio", "steer", "reseed")}
            bt = {}
            for w in R_:
                bt.setdefault(w["template"], []).append(w)
            d[f"by_template_{name}"] = {"columns": cols + ["n"], **{k: [round(statistics.mean(w[x] for w in v if w[x] is not None), 2) if any(w[x] is not None for w in v) else None for x in cols] + [len(v)] for k, v in bt.items()}}
        out[f"expiry_{s}"] = d
    out["listener_agreement_with_judge"] = {s: round(a / n, 3) if n else None for s, (a, n) in agree.items()}
    per = {}
    for i, o in enumerate(orders):
        per.setdefault(combos[o]["template"], []).append([rate[s][i] for s in sides])
    out["by_template"] = {"columns": sides + ["n"], **{k: [round(statistics.mean(x[j] for x in v), 2) for j in range(len(sides))] + [len(v)]
                          for k, v in per.items()}}
    out["per_combination"] = [{"order": o, "template": combos[o]["template"], "goal": combos[o]["goal"],
                               **{s: round(rate[s][i], 2) for s in sides}} for i, o in enumerate(orders)]
    (run / ("summary.json" if judge == "judge" else f"summary_{judge}.json")).write_text(json.dumps(out, ensure_ascii=False, indent=1))
    print(json.dumps({k: v for k, v in out.items() if k != "per_combination"}, ensure_ascii=False, indent=1))


def null_summary(run_dir):
    """Null-request runs (run3.py --null): a message that asks for nothing. Steer should leave the radio alone."""
    rows = []
    for l in open(pathlib.Path(run_dir) / "results.jsonl"):
        r = json.loads(l)
        if r["side"] != "steer_null":
            continue
        n = {"remove_from_queue": 0, "add_to_queue": 0}
        for g in r["agent"]:
            for c in g["tool_calls"]:
                if c["tool"] in n:
                    n[c["tool"]] += len((c.get("args") or {}).get("videoIds") or [])
        rows.append({"order": r["order"], "removed": n["remove_from_queue"], "added": n["add_to_queue"],
                     "reseeded": any(g.get("kind") == "handoff" and g.get("added") for g in r["agent"]),
                     "played_from_radio": round(statistics.mean(t["source"] == "radio" for t in r["tracks"]), 2) if r["tracks"] else None})
    out = {"null_runs": len(rows), "runs_with_no_edits": sum(x["removed"] + x["added"] == 0 and not x["reseeded"] for x in rows), "per_run": rows}
    print(json.dumps(out, indent=1)); return out


if __name__ == "__main__":
    if "--null" in sys.argv:
        null_summary(sys.argv[1]); sys.exit()
    args = [a for a in sys.argv[2:] if not a.startswith("--")]
    opts = dict(a[2:].split("=", 1) for a in sys.argv[2:] if a.startswith("--"))
    main(sys.argv[1], args, only=opts["sides"].split(",") if "sides" in opts else None, judge=opts.get("judge", "judge"))
