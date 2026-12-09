"""Tables for the poster run. Fit comes only from the blind judges' verdicts.
Arms: steer (live), native = YouTube Music controls (live), opus = Opus filter with the app-faithful refill
(RUN_opus_seed, judged in RUN/judge_seed), radio = the plain radio saved at the start of the scenario.
Every arm is scored out of 20 tracks; slots an arm never filled (its radio ran out) count as misses.
usage: python experiment/poster_tables.py runs/poster [runs/poster_s1 ...] [--drop=1]   (later dirs add scenarios; --drop removes orders from the first)"""
import json, pathlib, random, statistics, sys

N = 20
QWEN_IN, QWEN_OUT, TRACK_MIN = 0.113e-6, 0.85e-6, 3.5
ARMS = ["steer", "opus", "native", "radio"]
NAMES = {"steer": "Steer (Qwen + harness)", "opus": "Opus, filter only", "native": "YouTube Music controls", "radio": "Plain radio"}


def boot(xs, n=10000, seed=0):
    rng = random.Random(seed)
    m = sorted(statistics.mean(rng.choices(xs, k=len(xs))) for _ in range(n))
    return statistics.mean(xs), m[int(0.025 * n)], m[int(0.975 * n)]


def load(run, tag=""):
    run = pathlib.Path(run); rows = []
    key = json.load(open(run / "judge/key.json"))
    recs = {}
    for l in open(run / "results.jsonl"):
        r = json.loads(l); recs[(r["order"], r["side"])] = r
    op = {}
    f = pathlib.Path(str(run) + "_opus_seed") / "results.jsonl"
    if f.exists():
        for l in open(f):
            r = json.loads(l); op[r["order"]] = r
    for l in open(run / "combos.jsonl"):
        c = json.loads(l); o = c["order"]
        vf, sf = run / f"judge/verdict_{o}.json", run / f"judge_seed/verdict_{o}.json"
        if not vf.exists() or not sf.exists() or o not in op:
            print(f"  (scenario {tag}{o} not fully judged yet: skipped)"); continue
        v = json.load(open(vf))["verdicts"]; lab = {s: l_ for l_, s in key[str(o)].items()}
        fits = {"steer": [bool(x["fits"]) for x in v[lab["steer"]]], "native": [bool(x["fits"]) for x in v[lab["native"]]],
                "radio": [bool(x["fits"]) for x in v[lab["reference"]]],
                "opus": [bool(x["fits"]) for x in json.load(open(sf))["verdicts"]["A"]]}
        fits = {a: (x + [False] * N)[:N] for a, x in fits.items()}
        st = recs[(o, "steer")]
        phase = ([t["phase"] for t in st["tracks"]] + ["none"] * N)[:N]
        rows.append({"id": f"{tag}{o}", "template": c["template"], "goal": c["goal"], "anchor": f'{c["anchor"]["title"]} / {c["anchor"]["artist"]}',
                     "fits": fits, "phase": phase, "steer": st, "native": recs[(o, "native")], "opus": op[o]})
    return rows


def main(dirs, drop=()):
    rows = [r for r in load(dirs[0]) if r["id"] not in drop]
    for i, d in enumerate(dirs[1:]):
        rows += load(d, tag="r")
    out = {"scenarios": len(rows)}
    print(f"\n## Per scenario (tracks that fit, of {N})")
    print("| # | Request type | Request | " + " | ".join(NAMES[a] for a in ARMS) + " | Steer handed off at |")
    print("|---|---|---|" + "---|" * (len(ARMS) + 1))
    for r in rows:
        ho = next((i + 1 for i, p in enumerate(r["phase"]) if p == "handoff"), None)
        print(f'| {r["id"]} | {r["template"]} | {r["goal"][:48]} | ' + " | ".join(str(sum(r["fits"][a])) for a in ARMS) + f' | {ho or "never"} |')
    rate = {a: [statistics.mean(r["fits"][a]) for r in rows] for a in ARMS}
    print(f"\n## Overall fit ({len(rows)} scenarios, share of 20 tracks, bootstrap 95% CI)")
    print("| Arm | Fit | 95% CI |\n|---|---|---|")
    for a in ARMS:
        m, lo, hi = boot(rate[a]); out[f"fit_{a}"] = [round(m, 3), round(lo, 3), round(hi, 3)]
        print(f"| {NAMES[a]} | {m:.2f} | {lo:.2f} to {hi:.2f} |")
    print("\n## Steer minus each arm, paired by scenario")
    print("| Versus | Difference | 95% CI | Better / tied / worse |\n|---|---|---|---|")
    for a in ARMS[1:]:
        d = [x - y for x, y in zip(rate["steer"], rate[a])]; m, lo, hi = boot(d)
        out[f"diff_steer_{a}"] = [round(m, 3), round(lo, 3), round(hi, 3)]
        print(f"| {NAMES[a]} | {m:+.2f} | {lo:+.2f} to {hi:+.2f} | {sum(x > 0 for x in d)} / {sum(x == 0 for x in d)} / {sum(x < 0 for x in d)} |")
    print("\n## By request type (mean fit; n scenarios)")
    print("| Request type | n | " + " | ".join(NAMES[a] for a in ARMS) + " |\n|---|---|" + "---|" * len(ARMS))
    for t in dict.fromkeys(r["template"] for r in rows):
        rs = [r for r in rows if r["template"] == t]
        print(f"| {t} | {len(rs)} | " + " | ".join(f'{statistics.mean(statistics.mean(r["fits"][a]) for r in rs):.2f}' for a in ARMS) + " |")
    # inside the window vs after hand-off: every arm scored at the positions where Steer was in that phase
    print("\n## Inside Steer's window vs after hand-off (other arms scored at the same track positions)")
    print("| Phase | Scenarios | Tracks | " + " | ".join(NAMES[a] for a in ARMS) + " |\n|---|---|---|" + "---|" * len(ARMS))
    for ph, name in (("steering", "Inside the window"), ("handoff", "After hand-off")):
        per = {a: [] for a in ARMS}; nt = 0
        for r in rows:
            pos = [i for i, p in enumerate(r["phase"]) if p == ph]
            if not pos: continue
            nt += len(pos)
            for a in ARMS: per[a].append(statistics.mean(r["fits"][a][i] for i in pos))
        out[f"{ph}"] = {a: round(statistics.mean(per[a]), 3) for a in ARMS} if per["steer"] else None
        print(f"| {name} | {len(per['steer'])} | {nt} | " + " | ".join(f"{statistics.mean(per[a]):.2f}" if per[a] else "-" for a in ARMS) + " |")
        if per["steer"]:
            for a in ARMS[1:]:
                d = [x - y for x, y in zip(per["steer"], per[a])]; m, lo, hi = boot(d)
                out[f"diff_{ph}_steer_{a}"] = [round(m, 3), round(lo, 3), round(hi, 3)]
                print(f"|   Steer minus {NAMES[a]} | | | {m:+.2f} ({lo:+.2f} to {hi:+.2f}) | | | |")
    # effort and cost
    hours = len(rows) * (N + 1) * TRACK_MIN / 60
    print("\n## Effort and cost")
    print("| Arm | Taps per session | Messages per session | Model cost per listening hour |\n|---|---|---|---|")
    stk = [g for r in rows for g in r["steer"]["agent"]]
    s_cost = sum(g["tokens"]["prompt"] * QWEN_IN + g["tokens"]["completion"] * QWEN_OUT for g in stk) / hours
    o_cost = sum((g.get("cost_usd") or 0) for r in rows for g in r["opus"]["agent"]) / hours
    for a, cost in (("steer", f"${s_cost:.3f} (Qwen at OpenRouter price)"), ("opus", f"${o_cost:.2f} (API price reported by Claude Code)"), ("native", "none")):
        print(f"| {NAMES[a]} | {statistics.mean(r[a]['taps'] for r in rows):.1f} | {statistics.mean(r[a]['messages'] for r in rows):.1f} | {cost} |")
    msgs = [g["seconds"] for r in rows for g in r["steer"]["agent"] if g["kind"] == "message"]
    rev = [g["seconds"] for r in rows for g in r["steer"]["agent"] if g["kind"] == "review"]
    ho = [g["seconds"] for r in rows for g in r["steer"]["agent"] if g["kind"] == "handoff" and g.get("added")]
    idle = sum(g["kind"] == "idle" for g in stk)
    print(f"\nSteer latency: message median {statistics.median(msgs):.1f}s; review median {statistics.median(rev):.1f}s; hand-off median {statistics.median(ho) if ho else float('nan'):.1f}s ({len(ho)} hand-offs). "
          f"Track changes with no model call (request expired): {idle} of {idle + len(rev)}.")
    out.update(cost_steer=round(s_cost, 4), cost_opus=round(o_cost, 3), hours=round(hours, 1))
    pathlib.Path(dirs[0], "poster_summary.json").write_text(json.dumps(out, indent=1))


if __name__ == "__main__":
    a = [x for x in sys.argv[1:] if not x.startswith("--")]
    drop = [x.split("=")[1].split(",") for x in sys.argv[1:] if x.startswith("--drop=")]
    main(a, drop[0] if drop else ())
