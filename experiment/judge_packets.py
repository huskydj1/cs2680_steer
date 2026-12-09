"""Write one blind judging packet per combination for the judge agents.
Sessions are labelled A/B/C in a random order (YouTube Music side, Steer side, plain radio); the key is kept apart.
usage: python experiment/judge_packets.py RUN_DIR [EXTRA_RUN_DIR:name ...] [--sides=a,b] [--out=judge_dir]
Extra run dirs (e.g. a replay of a newer Steer on the same snapshots) add their steer sessions under the given name."""
import json, pathlib, random, sys

KEEP = ("album", "year", "upload_date", "length", "lyrics_language", "lyrics_start")


def line(i, t):
    facts = "; ".join(f"{k}: {t[k]}" for k in KEEP if t.get(k))
    return f"{i}. \"{t.get('title')}\" by {t.get('artist')} (videoId {t.get('videoId')})" + (f" [{facts}]" if facts else "")


def main(run_dir, extras=(), only=None, out_name="judge"):
    run = pathlib.Path(run_dir); out = run / out_name; out.mkdir(exist_ok=True)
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
    names_all = ["native", "steer"] + [e.split(":")[1] for e in extras]
    key = {}
    rng = random.Random(7)
    for o, c in sorted(combos.items()):
        sessions = {"reference": c["reference"]}
        for side in ["native", "steer"] + [n for n in names_all if n not in ("native", "steer")]:
            if (o, side) in recs and recs[(o, side)]["tracks"]:
                sessions[side] = recs[(o, side)]["tracks"]
        if only:
            sessions = {k: v for k, v in sessions.items() if k in only}
        names = list(sessions); rng.shuffle(names)
        labels = dict(zip("ABCDE", names)); key[o] = labels
        a = c["anchor"]
        parts = [f"# Judging packet, combination {o}",
                 f"A listener told their music app: **\"{c['goal']}\"**",
                 f"They said it while this track was playing: {line(0, a)[3:]}",
                 "Before that track, these two tracks had played: " + "; ".join(line(i + 1, t)[3:] for i, t in enumerate(c.get("before_anchor", []))) if c.get("before_anchor") else "Before that track, two other tracks had played in the session.",
                 "Below are several listening sessions (A, B, C, ...): the tracks that played after the request, in order. "
                 "For EVERY track in EVERY session, decide whether it fits the request. For requests about variety or "
                 "repetition, judge each track in the context of the tracks before it in the same session (and the "
                 "anchor). The same track can appear in several sessions; judge it the same way unless the request "
                 "depends on order."]
        for lab in "ABCDE":
            if lab in labels:
                parts.append(f"\n## Session {lab}")
                parts += [line(i + 1, t) for i, t in enumerate(sessions[labels[lab]])]
        (out / f"packet_{o}.md").write_text("\n".join(parts) + "\n")
    (out / "key.json").write_text(json.dumps(key, indent=1))
    print(f"wrote {len(combos)} packets to {out}")


if __name__ == "__main__":
    args = [a for a in sys.argv[2:] if not a.startswith("--")]
    opts = dict(a[2:].split("=", 1) for a in sys.argv[2:] if a.startswith("--"))
    main(sys.argv[1], args, only=opts["sides"].split(",") if "sides" in opts else None, out_name=opts.get("out", "judge"))
