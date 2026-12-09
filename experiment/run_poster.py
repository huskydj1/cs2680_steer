"""Poster run (2026-12-06): three arms on the product, with real listening time.
Per scenario: start the seed's radio in the app and save it. Then
- steer:   live in the app queue (expiring requests, hand-off to the signed-in radio);
- native:  live, YouTube Music's own controls (like / dislike / switch after 3 misses);
- frontier (Opus, filter only): at the same time, on a copy of the saved radio. It only removes tracks and never asks
  YouTube for anything, so it is not played in the app.
A track that fits plays FIT_S seconds; a miss is skipped after MISS_S. 20 tracks are scored after the request.
For "same album" requests the anchor is the first early radio track whose album has 10+ tracks (most are singles).
usage: python experiment/run_poster.py runs/poster [--only 1,2]      (Opus results go to runs/poster_opus)"""
import argparse, json, pathlib, sys, threading, time, traceback
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "experiment"))
import run2 as R, run3
from run2 import log, enrich, current, wait_change, new_rec, KEEP
from steer.ytm import YTM, reset_fast
from steer.vqueue import VirtualQueue
from steer.tools import Tools, facts_for, save_cache, SEARCH_META, _yt
import listener as L

N, FIT_S, MISS_S, PRE_S = 20, 15, 3, 5
R.SCORED = N
_T = Tools(None, {}, "/dev/null")


class EndlessQueue(VirtualQueue):
    """The Opus arm's copy of the radio. When its filtering leaves the queue (almost) empty, the radio carries on,
    as it would in the app: more of the signed-in radio, from the track now playing."""
    def _top_up(self):
        if len(self.items) - 1 - self.cur >= 5:
            return
        try:
            have = {t["videoId"] for t in self.items}
            for t in YTM().radio_tracks(self.items[self.cur]["videoId"], 60):
                if t["videoId"] not in have:
                    self.items.append(dict(t, selected=False))
        except Exception:
            pass

    def queue(self):
        self._top_up()
        return super().queue()

    def next(self):
        self._top_up()
        super().next()


R.VirtualQueue = EndlessQueue


def native_live(y, row, goal, anchor, rec):
    """YouTube Music's own controls, as in run2.native_run, with listening time."""
    t0 = time.time()
    note = run3.to_anchor(y, anchor, PRE_S)
    if note: rec["note"] = note
    played = [anchor["artist"]]
    if L.judge(goal, anchor, anchor, [])[0]:
        rec["ratings"].append(anchor["videoId"]); y.like(); rec["taps"] += 1
    time.sleep(PRE_S); y.next(); wait_change(y, anchor["videoId"])
    misses, last = 0, anchor["videoId"]
    for i in range(N):
        t, _, _ = current(y); started = time.time()
        if t["videoId"] == last:
            y.next(); wait_change(y, last); t, _, _ = current(y); started = time.time()
        last = t["videoId"]; t = enrich(t)
        fits, why = L.judge(goal, anchor, t, played)
        rec["tracks"].append({**t, "listener_fits": fits, "listener_why": why}); played.append(t["artist"])
        log(f"  [{row['order']:2d} native] {i+1:2d} {'fit ' if fits else 'MISS'} {t['title'][:34]} / {t['artist'][:18]}")
        rec["ratings"].append(t["videoId"]); rec["taps"] += 1
        if fits:
            y.like(); misses = 0
            time.sleep(max(0, FIT_S - (time.time() - started))); y.next(); wait_change(y, t["videoId"])
        else:
            time.sleep(max(0, MISS_S - (time.time() - started)))
            y.dislike(); misses += 1                        # a dislike also skips
            if not wait_change(y, t["videoId"], 5):
                y.next(); wait_change(y, t["videoId"])
            if misses >= 3:
                q = L.switch_query(goal, anchor)
                hits = _yt.search(q, filter="songs", limit=1)
                if hits:
                    y.start_radio(hits[0]["videoId"]); y.wait_song(hits[0]["videoId"], 10); y.wait_queue(10, 8)
                    rec["taps"] += 3; rec["switches"].append({"query": q, "to": f"{hits[0]['title']}"})
                    last = None
                misses = 0
    rec["seconds"] = round(time.time() - t0, 1)


def album_anchor(snapshot):
    """Index of the first early track (3rd to 10th) whose album has 10+ tracks, else 2."""
    for k in range(2, min(10, len(snapshot))):
        try:
            r = _T.get_album_tracks(videoId=snapshot[k]["videoId"])
            if len(r.get("tracks") or []) >= 10:
                return k
        except Exception:
            pass
    return 2


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out"); ap.add_argument("--schedule", default=str(ROOT / "experiment/schedule_poster.json")); ap.add_argument("--only", default="")
    a = ap.parse_args()
    out = pathlib.Path(a.out); out.mkdir(parents=True, exist_ok=True)
    opus = pathlib.Path(str(out) + "_opus"); opus.mkdir(exist_ok=True)
    only = {int(x) for x in a.only.split(",") if x}
    sched = json.load(open(a.schedule))["runs"]
    tpl = {t["id"]: t["text"] for t in json.load(open(ROOT / "experiment/templates.json"))["templates"]}
    seeds = {json.loads(l)["seed_query"]: json.loads(l)["seed"]["videoId"] for l in open(ROOT / "data/sessions.jsonl")}
    combf = out / "combos.jsonl"
    done = {json.loads(l)["order"] for l in open(combf)} if combf.exists() else set()
    pend_f = out / "pending_ratings.json"
    pending = json.loads(pend_f.read_text()) if pend_f.exists() else []
    wl = threading.Lock()
    y = YTM(); y.set_volume(0)
    T0 = time.time()

    def write(path, rec):
        with wl, open(path, "a") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    def clear_ratings():
        for v in list(pending):
            try:
                if reset_fast(y, v) == "INDIFFERENT":
                    pending.remove(v)
            except Exception:
                pass
        pend_f.write_text(json.dumps(pending))

    def opus_job(row, snapshot, goal, anchor, seed):
        rec = new_rec(row, "frontier", goal, anchor, snapshot)
        try:
            more = [t for t in y.radio_tracks(seed, 60) if t["videoId"] not in {s["videoId"] for s in snapshot}]
            R.frontier_run(row, snapshot + more, goal, anchor, rec)
            for i in range(1, len(rec["tracks"])):          # the copy ran out of radio: drop the repeats of its last track
                if rec["tracks"][i]["videoId"] == rec["tracks"][i - 1]["videoId"]:
                    rec["note"] = f"radio ran out after {i} tracks"; rec["tracks"] = rec["tracks"][:i]; break
        except Exception:
            rec["error"] = traceback.format_exc()[-500:]; log(f"[{row['order']} opus] FAILED\n" + traceback.format_exc())
        write(opus / "results.jsonl", rec); log(f"[{row['order']:2d} opus] done in {rec.get('seconds')}s, {len(rec['tracks'])} tracks")

    threads = []
    for row in sched:
        if (only and row["order"] not in only) or row["order"] in done:
            continue
        ts = time.time()
        clear_ratings()
        try:
            seed = seeds[row["seed"]]
            items, cur = run3.start(y, seed)
            snapshot = items[cur: cur + 50]
            snapshot = [dict(t, **{k: v for k, v in e.items() if k in KEEP}) for t, e in zip(snapshot, facts_for(snapshot))]
            if row["template"] == "same_source":
                k = album_anchor(snapshot)
                snapshot = snapshot[:2] + snapshot[k:]
            anchor = snapshot[2]
            # templates without a bracket are sent word for word: the listener model, asked to rephrase, narrowed
            # "instrumental versions of songs like this" to one song's instrumental (scenario 5), which nothing can meet
            goal = L.fill_goal(tpl[row["template"]], anchor) if "[" in tpl[row["template"]] else tpl[row["template"]]
            combo = {"order": row["order"], "seed": row["seed"], "template": row["template"], "goal": goal,
                     "anchor": anchor, "before_anchor": snapshot[:2], "reference": snapshot[3:3 + N], "snapshot": snapshot}
            log(f"scenario {row['order']}: {row['seed']} / {row['template']} -> {goal!r} (anchor {anchor['title']} / {anchor['artist']})")
            th = threading.Thread(target=opus_job, args=(row, snapshot, goal, anchor, seed)); th.start(); threads.append(th)
            first = True
            for side in row["side_order"]:
                if not first:
                    run3.start(y, seed)
                first = False
                rec = new_rec(row, side, goal, anchor, snapshot)
                try:
                    if side == "native":
                        try:
                            native_live(y, row, goal, anchor, rec)
                        finally:
                            pending += rec["ratings"]; pend_f.write_text(json.dumps(pending))
                        clear_ratings()
                    else:
                        note = run3.to_anchor(y, anchor, PRE_S)
                        if note: rec["note"] = note
                        run3.steer_session(y, row, goal, anchor, rec, out, n=N, fit_dwell=FIT_S, miss_dwell=MISS_S)
                except Exception:
                    rec["error"] = traceback.format_exc()[-500:]; log(f"[{row['order']} {side}] FAILED\n" + traceback.format_exc())
                write(out / "results.jsonl", rec)
                log(f"[{row['order']:2d} {side}] done in {rec.get('seconds')}s, taps {rec['taps']}, follow-ups {rec['followups']}")
            th.join(600)
            with open(combf, "a") as f:
                f.write(json.dumps(combo, ensure_ascii=False) + "\n")
            log(f"scenario {row['order']} complete in {time.time()-ts:.0f}s (total {time.time()-T0:.0f}s)")
        except Exception:
            log(f"scenario {row['order']} FAILED\n" + traceback.format_exc())
        save_cache()
    clear_ratings()
    log(f"ALL DONE in {time.time()-T0:.0f}s; ratings left unreset: {pending}")


if __name__ == "__main__":
    main()
