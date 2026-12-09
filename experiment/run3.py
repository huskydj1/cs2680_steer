"""Experiment runner v3: requests expire and YouTube's radio takes back over (steer/horizon.py).
Steer runs LIVE in the app's real queue, because the hand-off only exists if YouTube Music answers with a radio.
Per combination: start the seed's radio in the app, save it (the plain-radio reference), then run each side from a
fresh start of the same radio, one after the other:
- native: the app's own controls (like / dislike / switch), as in run2.
- steer: the listener sends the goal, skips misses, follows up after 2 misses in a row. Steer shapes only its
  window; when the window closes it re-seeds the radio and stops editing.
Every played track records where it came from (radio / steer / reseed) and whether Steer's window was open.
usage: python experiment/run3.py OUT_DIR [--schedule experiment/schedule.json] [--only 1,2] [--sides native,steer]
       python experiment/run3.py OUT_DIR --replay RUN_DIR      # dev loop on saved radios; hand-off radio is NOT signed in
       python experiment/run3.py OUT_DIR --null 5              # "this is great, keep going": Steer should change nothing"""
import argparse, json, pathlib, sys, time, traceback
from concurrent.futures import ThreadPoolExecutor
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "experiment"))
import run2 as R
from run2 import log, enrich, current, wait_change, new_rec, KEEP
from steer.ytm import YTM, reset_fast
from steer.agent import Steer
from steer.horizon import Horizon
from steer.vqueue import VirtualQueue
from steer.tools import facts_for, save_cache
import listener as L

SCORED = 30            # tracks scored after the request: the 10-track window, then what YouTube plays on its own
R.SCORED = SCORED      # the native side runs for the same length
NULL_GOAL, NULL_TRACKS = "This is great, keep going.", 12


class Player:
    """The few playback operations a run needs, on the live app or on a saved copy of a radio."""
    def __init__(self, q):
        self.q, self.live = q, not getattr(q, "virtual", False)

    def now(self):
        if self.live:
            return current(self.q)[0]
        items, cur = self.q.queue()
        return items[cur]

    def next(self, old):
        if self.live:
            time.sleep(R.DWELL); self.q.next(); wait_change(self.q, old)
        else:
            self.q.next()


def to_anchor(y, anchor, dwell=None):
    """Live: get the anchor playing, as the third track of the session. Returns a note if the radio came back different."""
    for _ in range(2):
        t, _, _ = current(y); time.sleep(R.DWELL if dwell is None else dwell); y.next(); wait_change(y, t["videoId"])
    t, items, cur = current(y)
    if t["videoId"] == anchor["videoId"]:
        return None
    find = lambda: next((i for i, x in enumerate(y.queue()[0]) if i > cur and x["videoId"] == anchor["videoId"]), None)
    idx = find()
    if idx is None:
        y.add(anchor["videoId"])
        for _ in range(16):                                # the app takes about a second to show an added track
            time.sleep(0.5); idx = find()
            if idx is not None:
                break
    if idx is None:
        raise RuntimeError("could not put the anchor in the queue")
    y.set_index(idx)
    if not y.wait_song(anchor["videoId"], 8):
        raise RuntimeError("could not jump to the anchor")
    return f"radio differed on restart: jumped to the anchor (was at {t['title']})"


def steer_session(q, row, goal, anchor, rec, notes_dir, n=SCORED, listen=True, fit_dwell=0, miss_dwell=0):
    """One Steer run. q is the live app client or a VirtualQueue, positioned on the anchor."""
    t0, p = time.time(), Player(q)
    items, cur = q.queue()
    session = {"played": [f'{t["title"]} - {t["artist"]}' for t in items[:cur + 1]], "skipped": []}
    hz = Horizon()
    agent = Steer(q, session, notes_dir / f"notes_{row['order']}.json", horizon=hz)
    rec["agent"].append(agent.on_message(goal)); rec["messages"] += 1
    p.next(anchor["videoId"])
    played, misses, last = [anchor["artist"]], 0, anchor["videoId"]
    for i in range(n):
        t = p.now(); started = time.time()
        if p.live and t["videoId"] == last:                # a late skip: don't log the same track twice
            p.next(last); t = p.now()
        if t["videoId"] == last:                           # the queue has ended: stop, don't score the same track again
            rec["note"] = (rec.get("note", "") + f" queue ended after {i} tracks").strip(); break
        last = t["videoId"]; t = enrich(t)
        source = "steer" if t["videoId"] in agent.tools.added else "reseed" if t["videoId"] in agent.reseeded else "radio"
        phase = "steering" if hz.open else "handoff"
        fits, why = L.judge(goal, anchor, t, played) if listen else (True, "")
        rec["tracks"].append({**t, "listener_fits": fits, "listener_why": why, "source": source, "phase": phase,
                              "window_left": hz.left})
        played.append(t["artist"]); session["played"].append(f'{t["title"]} - {t["artist"]}')
        log(f"  [{row['order']:2d} steer ] {i+1:2d} {'fit ' if fits else 'MISS'} {source:6s} w{hz.left:<2d} {t['title'][:32]} / {t['artist'][:16]}")
        if not fits:
            rec["taps"] += 1; misses += 1; session["skipped"].append(f'{t["title"]} - {t["artist"]}')
        else:
            misses = 0
        h = agent.on_track_change(t, skipped=not fits)     # shrinks the window; may hand back to YouTube's radio
        if h:
            rec["agent"].append(h)
            log(f"  [{row['order']:2d} steer ] hand-off from {h['seed'].get('title')!r}: +{h['added']} -{h['removed']} in {h['seconds']}s {h.get('mode') or ''} {h.get('note') or h.get('error') or ''}")
        if misses >= 2:
            msg = L.followup(goal, rec["tracks"][-2:]); rec["messages"] += 1; rec["followups"] += 1; misses = 0
            rec["followup_texts"].append(msg)
            rec["agent"].append(agent.on_message(msg))
        rec["agent"].append(agent.on_queue_review())
        if p.live:                                         # listening time: a track that fits plays on, a miss is skipped
            time.sleep(max(0, (fit_dwell if fits else miss_dwell) - (time.time() - started)))
        p.next(t["videoId"])
    rec["handoffs"], rec["rules"] = hz.handoffs, hz.rules
    rec["seconds"] = round(time.time() - t0, 1)


def start(y, seed):
    y.start_radio(seed); y.wait_song(seed, 12)
    return y.wait_queue(25, 12)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out"); ap.add_argument("--schedule", default=str(ROOT / "experiment/schedule.json"))
    ap.add_argument("--only", default=""); ap.add_argument("--sides", default="native,steer")
    ap.add_argument("--replay", default=""); ap.add_argument("--null", type=int, default=0); ap.add_argument("--workers", type=int, default=6)
    a = ap.parse_args()
    out = pathlib.Path(a.out); out.mkdir(parents=True, exist_ok=True)
    only = {int(x) for x in a.only.split(",") if x}
    resf, combf = out / "results.jsonl", out / "combos.jsonl"
    T0 = time.time()

    def write(rec):
        with open(resf, "a") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    if a.replay:                                           # saved radios, Steer side only, in parallel
        src = [json.loads(l) for l in open(pathlib.Path(a.replay) / "combos.jsonl")]
        def job(c):
            row = {"order": c["order"], "seed": c["seed"], "template": c["template"]}
            rec = new_rec(row, "steer", c["goal"], c["anchor"], c["snapshot"])
            try:
                steer_session(VirtualQueue(c["snapshot"], 2), row, c["goal"], c["anchor"], rec, out)
            except Exception:
                rec["error"] = traceback.format_exc()[-500:]
            return rec
        combf.write_text("".join(json.dumps(c, ensure_ascii=False) + "\n" for c in src))
        for rec in ThreadPoolExecutor(a.workers).map(job, [c for c in src if not only or c["order"] in only]):
            write(rec); log(f"[{rec['order']:2d} steer] done in {rec.get('seconds')}s, follow-ups {rec['followups']} {rec.get('error', '')}")
        save_cache(); log(f"REPLAY DONE in {time.time()-T0:.0f}s"); return

    sched = json.load(open(a.schedule))["runs"]
    tpl = {t["id"]: t["text"] for t in json.load(open(ROOT / "experiment/templates.json"))["templates"]}
    seeds = {json.loads(l)["seed_query"]: json.loads(l)["seed"]["videoId"] for l in open(ROOT / "data/sessions.jsonl")}
    sides = a.sides.split(",")
    done = {json.loads(l)["order"] for l in open(combf)} if combf.exists() else set()
    pend_f = out / "pending_ratings.json"
    pending = json.loads(pend_f.read_text()) if pend_f.exists() else []
    y = YTM(); y.set_volume(0)

    def clear_ratings():
        for v in list(pending):
            if reset_fast(y, v) == "INDIFFERENT":
                pending.remove(v)
        pend_f.write_text(json.dumps(pending))

    if a.null:                                             # a message that asks for nothing: Steer should leave the radio alone
        for row in [r for r in sched if not only or r["order"] in only][: a.null]:
            try:
                items, cur = start(y, seeds[row["seed"]])
                anchor = items[cur + 2]
                rec = new_rec(row, "steer_null", NULL_GOAL, anchor, items[cur: cur + 50])
                to_anchor(y, anchor)
                before = [t["videoId"] for t in y.queue()[0]]
                steer_session(y, row, NULL_GOAL, anchor, rec, out, n=NULL_TRACKS, listen=False)
                rec["snapshot_ids"] = before
                write(rec)
                ed = [c for g in rec["agent"] for c in g["tool_calls"] if c["tool"] in ("remove_from_queue", "add_to_queue")]
                log(f"[{row['order']:2d} null ] queue edits: {len(ed)}; from radio: {sum(t['source'] == 'radio' for t in rec['tracks'])}/{len(rec['tracks'])}")
            except Exception:
                log(f"null {row['order']} FAILED\n" + traceback.format_exc())
        save_cache(); log(f"NULL RUNS DONE in {time.time()-T0:.0f}s"); return

    for row in sched:
        if (only and row["order"] not in only) or row["order"] in done:
            continue
        clear_ratings()
        try:
            seed = seeds[row["seed"]]
            items, cur = start(y, seed)
            snapshot = items[cur: cur + 50]
            snapshot = [dict(t, **{k: v for k, v in e.items() if k in KEEP}) for t, e in zip(snapshot, facts_for(snapshot))]
            anchor = snapshot[2]
            goal = L.fill_goal(tpl[row["template"]], anchor)
            combo = {"order": row["order"], "seed": row["seed"], "template": row["template"], "goal": goal,
                     "anchor": anchor, "before_anchor": snapshot[:2], "reference": snapshot[3:3 + SCORED], "snapshot": snapshot}
            log(f"combo {row['order']}: {row['seed']} / {row['template']} -> {goal!r} (anchor {anchor['title']} / {anchor['artist']})")
            first = True
            for side in [s for s in row.get("side_order", sides) if s in sides]:    # the schedule alternates which side goes first
                if not first:
                    start(y, seed)                         # every side starts from a fresh start of the same radio
                first = False
                rec = new_rec(row, side, goal, anchor, snapshot)
                try:
                    if side == "native":
                        try:
                            R.native_run(y, row, goal, anchor, rec)
                        finally:                           # ratings must be reset even if the run fails
                            pending += rec["ratings"]; pend_f.write_text(json.dumps(pending))
                        clear_ratings()
                    else:
                        note = to_anchor(y, anchor)
                        if note: rec["note"] = note
                        steer_session(y, row, goal, anchor, rec, out)
                except Exception:
                    rec["error"] = traceback.format_exc()[-500:]; log(f"[{row['order']} {side}] FAILED\n" + traceback.format_exc())
                write(rec); log(f"[{row['order']:2d} {side}] done in {rec.get('seconds')}s, taps {rec['taps']}, follow-ups {rec['followups']}")
            with open(combf, "a") as f:
                f.write(json.dumps(combo, ensure_ascii=False) + "\n")
        except Exception:
            log(f"combo {row['order']} FAILED\n" + traceback.format_exc())
        save_cache()
    clear_ratings()
    log(f"ALL DONE in {time.time()-T0:.0f}s; ratings left unreset: {pending}")


if __name__ == "__main__":
    main()
