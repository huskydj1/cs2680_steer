"""Experiment runner v2 (see PROTOCOL.md).
Per combination: start the seed's radio in the app once and snapshot it. Both sides start from that snapshot:
- native: live in the app (like / dislike / switch), sequential.
- steer: on a copy of the snapshot queue (Steer only edits the queue), run in parallel threads.
usage: python experiment/run2.py OUT_DIR [--schedule experiment/schedule.json] [--only 1,2] [--workers 6]"""
import argparse, json, os, pathlib, sys, threading, time, traceback
from concurrent.futures import ThreadPoolExecutor
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "experiment"))
from steer.ytm import YTM, reset_fast
from steer.agent import Steer
from steer.vqueue import VirtualQueue
from steer.tools import facts_for, track_facts, save_cache, _yt
import listener as L

SCORED, DWELL = 15, 0.3
KEEP = ("album", "year", "upload_date", "length", "lyrics_language", "lyrics_start")
_print = threading.Lock()


def log(*a):
    with _print:
        print(time.strftime("%H:%M:%S"), *a, flush=True)


def enrich(t):
    f = track_facts(t["videoId"], t.get("title"), t.get("artist"))
    return {**t, **{k: f.get(k) for k in KEEP if f.get(k) not in (None, "")}}


def wait_change(y, old, timeout=8):
    end = time.time() + timeout
    while time.time() < end:
        v = (y.song() or {}).get("videoId")
        if v and v != old:
            time.sleep(0.4); return True
        time.sleep(0.25)
    return False


def current(y):
    for _ in range(10):
        items, cur = y.queue()
        if cur is not None:
            return items[cur], items, cur
        time.sleep(0.5)
    raise RuntimeError("no current track")


def native_run(y, row, goal, anchor, rec):
    t0 = time.time()
    for _ in range(2):                                   # tracks 1-2, then the anchor plays
        t, _, _ = current(y); time.sleep(DWELL); y.next(); wait_change(y, t["videoId"])
    t, _, _ = current(y)
    if t["videoId"] != anchor["videoId"]:
        rec["note"] = f"anchor mismatch: {t['title']}"
    played = [anchor["artist"]]
    fits, _ = L.judge(goal, anchor, anchor, [])
    if fits:
        rec["ratings"].append(anchor["videoId"]); y.like(); rec["taps"] += 1
    time.sleep(DWELL); y.next(); wait_change(y, anchor["videoId"])
    misses = 0
    last = anchor["videoId"]
    for i in range(SCORED):
        t, _, _ = current(y)
        if t["videoId"] == last:                      # a late skip: don't log the same track twice
            y.next(); wait_change(y, last); t, _, _ = current(y)
        last = t["videoId"]; t = enrich(t)
        fits, why = L.judge(goal, anchor, t, played)
        rec["tracks"].append({**t, "listener_fits": fits, "listener_why": why}); played.append(t["artist"])
        log(f"  [{row['order']:2d} native] {i+1:2d} {'fit ' if fits else 'MISS'} {t['title'][:34]} / {t['artist'][:18]}")
        if fits:
            rec["ratings"].append(t["videoId"]); y.like(); rec["taps"] += 1; misses = 0
            time.sleep(DWELL); y.next(); wait_change(y, t["videoId"])
        else:
            rec["ratings"].append(t["videoId"]); y.dislike(); rec["taps"] += 1; misses += 1
            if not wait_change(y, t["videoId"], 5):
                y.next(); wait_change(y, t["videoId"])
            if misses >= 3:
                q = L.switch_query(goal, anchor)
                hits = _yt.search(q, filter="songs", limit=1)
                if hits:
                    y.start_radio(hits[0]["videoId"]); y.wait_song(hits[0]["videoId"], 10); y.wait_queue(10, 8)
                    rec["taps"] += 3; rec["switches"].append({"query": q, "to": f"{hits[0]['title']}"})
                misses = 0
    rec["seconds"] = round(time.time() - t0, 1)


def steer_run(row, snapshot, goal, anchor, rec, notes_dir):
    t0 = time.time()
    vq = VirtualQueue(snapshot, 2)
    session = {"played": [f'{t["title"]} - {t["artist"]}' for t in snapshot[:3]], "skipped": []}
    agent = Steer(vq, session, notes_dir / f"notes_{row['order']}.json")
    rec["agent"].append(agent.on_message(goal)); rec["messages"] += 1
    vq.next()
    played, misses = [anchor["artist"]], 0
    for i in range(SCORED):
        t = enrich(vq.queue()[0][vq.cur])
        fits, why = L.judge(goal, anchor, t, played)
        rec["tracks"].append({**t, "listener_fits": fits, "listener_why": why}); played.append(t["artist"])
        session["played"].append(f'{t["title"]} - {t["artist"]}')
        log(f"  [{row['order']:2d} steer ] {i+1:2d} {'fit ' if fits else 'MISS'} {t['title'][:34]} / {t['artist'][:18]}")
        if not fits:
            rec["taps"] += 1; misses += 1; session["skipped"].append(f'{t["title"]} - {t["artist"]}')
            if misses >= 2:
                msg = L.followup(goal, rec["tracks"][-2:]); rec["messages"] += 1; rec["followups"] += 1; misses = 0
                rec["followup_texts"].append(msg)
                rec["agent"].append(agent.on_message(msg))
        else:
            misses = 0
        rec["agent"].append(agent.on_queue_review())
        vq.next()
    rec["seconds"] = round(time.time() - t0, 1)


FRONTIER_MODEL = "claude-cli:opus"


def frontier_run(row, snapshot, goal, anchor, rec):
    """Minimal frontier baseline: same listener rule as Steer; at each step one tool-less call that can only
    remove queued tracks, given the user's messages, the played songs and the queue."""
    t0 = time.time()
    vq = VirtualQueue(snapshot, 2)
    msgs, played = [goal], [f'{t["title"]} - {t["artist"]}' for t in snapshot[:3]]

    def step(kind):
        items, cur = vq.queue()
        q = [{"videoId": t["videoId"], "title": t["title"], "artist": t["artist"], "album": t.get("album"),
              "year": t.get("year"), "length": t.get("length")} for t in items[cur + 1: cur + 21]]
        ts = time.time()
        rm, r = L.frontier_filter(FRONTIER_MODEL, msgs, played, q)
        for v in rm:
            items, cur = vq.queue()
            idx = next((i for i, t in enumerate(items) if i > cur and t["videoId"] == v), None)
            if idx is not None:
                vq.remove(idx)
        rec["agent"].append({"kind": kind, "seconds": round(time.time() - ts, 2), "steps": 1,
                             "tool_calls": [{"tool": "remove_from_queue", "args": {"videoIds": rm}}] if rm else [],
                             "tokens": {"prompt": r.usage.prompt_tokens, "completion": r.usage.completion_tokens},
                             "cost_usd": getattr(r, "cost_usd", None), "reply": ""})
    step("message"); rec["messages"] += 1
    vq.next()
    seen, misses = [anchor["artist"]], 0
    for i in range(SCORED):
        t = enrich(vq.queue()[0][vq.cur])
        fits, why = L.judge(goal, anchor, t, seen)
        rec["tracks"].append({**t, "listener_fits": fits, "listener_why": why}); seen.append(t["artist"])
        played.append(f'{t["title"]} - {t["artist"]}' + ("" if fits else " (skipped)"))
        log(f"  [{row['order']:2d} front ] {i+1:2d} {'fit ' if fits else 'MISS'} {t['title'][:34]} / {t['artist'][:18]}")
        if not fits:
            rec["taps"] += 1; misses += 1
            if misses >= 2:
                m = L.followup(goal, rec["tracks"][-2:]); rec["messages"] += 1; rec["followups"] += 1; misses = 0
                rec["followup_texts"].append(m); msgs.append(m)
                step("message")
        else:
            misses = 0
        step("review")
        vq.next()
    rec["seconds"] = round(time.time() - t0, 1)


def new_rec(row, side, goal, anchor, snapshot):
    return {"order": row["order"], "side": side, "seed": row["seed"], "template": row["template"], "goal": goal,
            "anchor": anchor, "tracks": [], "taps": 0, "messages": 0, "followups": 0, "followup_texts": [],
            "ratings": [], "switches": [], "agent": [], "started": time.strftime("%Y-%m-%dT%H:%M:%S")}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out"); ap.add_argument("--schedule", default=str(ROOT / "experiment/schedule.json"))
    ap.add_argument("--only", default=""); ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--sides", default="native,steer")
    ap.add_argument("--replay", default="", help="run dir whose combos (snapshots, goals) to replay; queue-only sides (steer, frontier)")
    a = ap.parse_args()
    out = pathlib.Path(a.out); out.mkdir(parents=True, exist_ok=True)
    sched = json.load(open(a.schedule))["runs"]
    tpl = {t["id"]: t["text"] for t in json.load(open(ROOT / "experiment/templates.json"))["templates"]}
    seeds = {json.loads(l)["seed_query"]: json.loads(l)["seed"]["videoId"] for l in open(ROOT / "data/sessions.jsonl")}
    only = {int(x) for x in a.only.split(",") if x}
    sides = a.sides.split(",")
    resf, combf = out / "results.jsonl", out / "combos.jsonl"
    done = {json.loads(l)["order"] for l in open(combf)} if combf.exists() else set()
    pend_f = out / "pending_ratings.json"
    pending = json.loads(pend_f.read_text()) if pend_f.exists() else []
    pool = ThreadPoolExecutor(a.workers); futures = []; wlock = threading.Lock()
    T0 = time.time()
    if a.replay:
        src = [json.loads(l) for l in open(pathlib.Path(a.replay) / "combos.jsonl")]
        def job(c, side):
            row = {"order": c["order"], "seed": c["seed"], "template": c["template"]}
            rec = new_rec(row, side, c["goal"], c["anchor"], c["snapshot"])
            try:
                if side == "frontier":
                    frontier_run(row, c["snapshot"], c["goal"], c["anchor"], rec)
                else:
                    steer_run(row, c["snapshot"], c["goal"], c["anchor"], rec, out)
            except Exception:
                rec["error"] = traceback.format_exc()[-500:]
            with wlock, open(resf, "a") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            log(f"[{c['order']:2d} {side}] done in {rec.get('seconds')}s, follow-ups {rec['followups']}")
        with open(combf, "w") as f:
            for c in src:
                f.write(json.dumps(c, ensure_ascii=False) + "\n")
        jobs = [(c, sd) for c in src if not only or c["order"] in only for sd in sides if sd in ("steer", "frontier")]
        list(pool.map(lambda x: job(*x), jobs))
        save_cache(); log(f"REPLAY DONE in {time.time()-T0:.0f}s"); return
    y = YTM(); y.set_volume(0)

    def write(rec):
        with wlock, open(resf, "a") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    def steer_job(row, snapshot, goal, anchor):
        rec = new_rec(row, "steer", goal, anchor, snapshot)
        try:
            steer_run(row, snapshot, goal, anchor, rec, out)
            write(rec); log(f"[{row['order']:2d} steer ] done in {rec['seconds']}s, follow-ups {rec['followups']}")
        except Exception:
            rec["error"] = traceback.format_exc()[-500:]; write(rec); log(f"[{row['order']} steer] FAILED\n" + traceback.format_exc())

    for row in sched:
        if (only and row["order"] not in only) or row["order"] in done:
            continue
        for v in list(pending):
            if reset_fast(y, v) == "INDIFFERENT":
                pending.remove(v)
        pend_f.write_text(json.dumps(pending))
        try:
            seed = seeds[row["seed"]]
            y.start_radio(seed); y.wait_song(seed, 12)
            items, cur = y.wait_queue(25, 12)
            snapshot = [enrich(t) for t in items[cur: cur + 50]] if False else items[cur: cur + 50]
            snapshot = [dict(t, **{k: v for k, v in e.items() if k in KEEP}) for t, e in
                        zip(snapshot, facts_for(snapshot))]
            anchor = snapshot[2]
            goal = L.fill_goal(tpl[row["template"]], anchor)
            combo = {"order": row["order"], "seed": row["seed"], "template": row["template"], "goal": goal,
                     "anchor": anchor, "before_anchor": snapshot[:2], "reference": snapshot[3:3 + SCORED], "snapshot": snapshot}
            log(f"combo {row['order']}: {row['seed']} / {row['template']} -> {goal!r} (anchor {anchor['title']} / {anchor['artist']})")
            if "steer" in sides:
                futures.append(pool.submit(steer_job, row, snapshot, goal, anchor))
            if "native" in sides:
                rec = new_rec(row, "native", goal, anchor, snapshot)
                try:
                    native_run(y, row, goal, anchor, rec)
                finally:                               # ratings must be reset even if the run fails
                    pending += rec["ratings"]; pend_f.write_text(json.dumps(pending))
                write(rec); log(f"[{row['order']:2d} native] done in {rec['seconds']}s, taps {rec['taps']}")
            with open(combf, "a") as f:
                f.write(json.dumps(combo, ensure_ascii=False) + "\n")
        except Exception:
            log(f"combo {row['order']} FAILED\n" + traceback.format_exc())
        save_cache()
    for v in list(pending):
        if reset_fast(y, v) == "INDIFFERENT":
            pending.remove(v)
    pend_f.write_text(json.dumps(pending))
    log(f"native side done at {time.time()-T0:.0f}s; waiting for steer runs")
    for f in futures:
        f.result()
    save_cache()
    log(f"ALL DONE in {time.time()-T0:.0f}s; ratings left unreset: {pending}")


if __name__ == "__main__":
    main()
