"""Run the experiment in experiment/PROTOCOL.md against the live desktop app.
usage: python experiment/run.py OUT_DIR [--sides native,steer] [--only 1,2] [--scored 15] [--dwell 3]
Resumable: (order, side) pairs already in OUT_DIR/results.jsonl are skipped."""
import argparse, json, os, pathlib, sys, time, traceback
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "experiment"))
import httpx
from steer.ytm import YTM, reset_rating
from steer.agent import Steer
from steer.tools import Tools
import listener as L

FRONTIER_MODEL = os.environ.get("FRONTIER_MODEL", "anthropic/claude-opus-5.5")


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def cur_track(y):
    items, cur = y.queue()
    return (items[cur] if cur is not None else None), items, cur


def wait_change(y, old_vid, timeout=20):
    end = time.time() + timeout
    while time.time() < end:
        s = y.song() or {}
        if s.get("videoId") and s.get("videoId") != old_vid:
            time.sleep(1.5); return True
        time.sleep(0.5)
    return False


def advance(y, vid):
    y.next(); wait_change(y, vid)


def server_ok():
    try:
        return httpx.get("http://127.0.0.1:30100/health", timeout=10).status_code == 200
    except Exception:
        return False


def run_one(y, row, side, template_text, seed_vid, a, out):
    rec = {"order": row["order"], "side": side, "seed": row["seed"], "template": row["template"],
           "started": time.strftime("%Y-%m-%dT%H:%M:%S"), "tracks": [], "taps": 0, "messages": 0, "followups": 0,
           "ratings": [], "agent": []}
    session = {"played": [], "skipped": []}
    y.start_radio(seed_vid, wait=8)
    # tracks 1-2: play briefly
    for _ in range(2):
        t, _, _ = cur_track(y); session["played"].append(f'{t["title"]} - {t["artist"]}')
        time.sleep(a.dwell); advance(y, t["videoId"])
    anchor, items, cur = cur_track(y)
    rec["anchor"] = anchor
    rec["goal"] = goal = L.fill_goal(template_text, anchor)
    rec["reference_queue"] = items[cur + 1: cur + 1 + a.scored]       # plain radio, no feedback
    log(f"  goal: {goal}")
    agent = None; user_msgs = [goal]
    if side == "steer":
        agent = Steer(y, session, out / f"notes_{row['order']}_{side}.json")
        r = agent.on_message(goal); rec["messages"] += 1; rec["agent"].append(r)
    elif side == "frontier":
        rec["messages"] += 1
        frontier_step(y, rec, user_msgs, session)
    else:  # native: apply the rule to the anchor too (like it if it fits), unscored
        fits, _ = L.judge(goal, anchor, anchor, [])
        if fits:
            y.like(); rec["taps"] += 1; rec["ratings"].append(anchor["videoId"])
    session["played"].append(f'{anchor["title"]} - {anchor["artist"]}')
    advance(y, anchor["videoId"])
    misses = []
    for i in range(a.scored):
        t, _, _ = cur_track(y)
        if t is None:
            time.sleep(2); t, _, _ = cur_track(y)
        earlier = [p.split(" - ")[-1] for p in session["played"]]
        fits, why = L.judge(goal, anchor, t, earlier)
        rec["tracks"].append({**t, "fits": fits, "why": why})
        session["played"].append(f'{t["title"]} - {t["artist"]}')
        log(f"  {i+1:2d} {'FIT ' if fits else 'MISS'} {t['title'][:40]} / {t['artist'][:20]} ({why})")
        if side == "native":
            if fits:
                y.like(); rec["taps"] += 1; rec["ratings"].append(t["videoId"]); misses = []
                time.sleep(a.dwell); advance(y, t["videoId"])
            else:
                y.dislike(); rec["taps"] += 1; rec["ratings"].append(t["videoId"]); misses.append(t)
                wait_change(y, t["videoId"])
                if len(misses) >= 3:
                    q = L.switch_query(goal, anchor)
                    from steer.tools import _yt
                    hits = _yt.search(q, filter="songs", limit=1)
                    if hits:
                        y.start_radio(hits[0]["videoId"], wait=8); rec["taps"] += 3
                        rec.setdefault("switches", []).append({"query": q, "to": hits[0]["title"]})
                        log(f"     switch -> {q!r}: {hits[0]['title']}")
                    misses = []
        else:
            if fits:
                misses = []; time.sleep(a.dwell)
            else:
                rec["taps"] += 1; misses.append(t); session["skipped"].append(f'{t["title"]} - {t["artist"]}')
                if len(misses) >= 2:
                    msg = L.followup(goal, misses); user_msgs.append(msg)
                    rec["messages"] += 1; rec["followups"] += 1; misses = []
                    log(f"     follow-up: {msg}")
                    if side == "steer":
                        rec["agent"].append(agent.on_message(msg))
            if side == "steer":
                rec["agent"].append(agent.on_queue_review())
            else:
                frontier_step(y, rec, user_msgs, session)
            advance(y, t["videoId"])
    # score the no-feedback reference with the same judge
    ref, earlier = [], [anchor["artist"]]
    for t in rec["reference_queue"]:
        fits, why = L.judge(goal, anchor, t, earlier); earlier.append(t["artist"])
        ref.append({**t, "fits": fits, "why": why})
    rec["reference_queue"] = ref
    rec["fit"] = sum(t["fits"] for t in rec["tracks"]) / max(1, len(rec["tracks"]))
    rec["reference_fit"] = sum(t["fits"] for t in ref) / max(1, len(ref))
    rec["finished"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    return rec


def frontier_step(y, rec, user_msgs, session):
    tools = Tools(y, session, "/dev/null")
    q = tools.get_queue(12)["upcoming"]
    t0 = time.time()
    remove, r = L.frontier_filter(FRONTIER_MODEL, user_msgs, session["played"], q)
    removed = tools.remove_from_queue(remove)["removed"] if remove else []
    rec["agent"].append({"kind": "frontier", "removed": removed, "seconds": round(time.time() - t0, 2),
                         "tokens": {"prompt": r.usage.prompt_tokens, "completion": r.usage.completion_tokens}})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out"); ap.add_argument("--sides", default="native,steer"); ap.add_argument("--only", default="")
    ap.add_argument("--scored", type=int, default=15); ap.add_argument("--dwell", type=float, default=3)
    a = ap.parse_args()
    out = pathlib.Path(a.out); out.mkdir(parents=True, exist_ok=True)
    sched = json.load(open(ROOT / "experiment/schedule.json"))["runs"]
    tpl = {t["id"]: t["text"] for t in json.load(open(ROOT / "experiment/templates.json"))["templates"]}
    seeds = {json.loads(l)["seed_query"]: json.loads(l)["seed"]["videoId"] for l in open(ROOT / "data/sessions.jsonl")}
    resf = out / "results.jsonl"
    done = {(json.loads(l)["order"], json.loads(l)["side"]) for l in open(resf)} if resf.exists() else set()
    sides = a.sides.split(",")
    only = {int(x) for x in a.only.split(",") if x}
    y = YTM(); y.set_volume(0)
    pending_ratings = json.loads((out / "pending_ratings.json").read_text()) if (out / "pending_ratings.json").exists() else []
    for row in sched:
        if only and row["order"] not in only:
            continue
        for side in [s for s in row["side_order"] + (["frontier"] if "frontier" in sides else []) if s in sides]:
            if (row["order"], side) in done:
                continue
            for v in list(pending_ratings):               # reset ratings left by the previous run
                st = reset_rating(y, v); log(f"reset {v}: {st}")
                if st == "INDIFFERENT":
                    pending_ratings.remove(v)
            (out / "pending_ratings.json").write_text(json.dumps(pending_ratings))
            for k in range(30):
                if server_ok() or side == "native" and os.environ.get("JUDGE_MODEL", "local") != "local":
                    break
                log("model server down; waiting"); time.sleep(60)
            log(f"run {row['order']} {side}: {row['seed']} / {row['template']}")
            try:
                rec = run_one(y, row, side, tpl[row["template"]], seeds[row["seed"]], a, out)
            except Exception:
                log("FAILED\n" + traceback.format_exc()); continue
            pending_ratings += rec["ratings"]
            (out / "pending_ratings.json").write_text(json.dumps(pending_ratings))
            with open(resf, "a") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            log(f"  done: fit {rec['fit']:.2f} (no-feedback {rec['reference_fit']:.2f}), taps {rec['taps']}, "
                f"messages {rec['messages']}, follow-ups {rec['followups']}")
    for v in list(pending_ratings):
        st = reset_rating(y, v); log(f"final reset {v}: {st}")
        if st == "INDIFFERENT":
            pending_ratings.remove(v)
    (out / "pending_ratings.json").write_text(json.dumps(pending_ratings))
    log("all done; ratings left unreset: " + json.dumps(pending_ratings))


if __name__ == "__main__":
    main()
