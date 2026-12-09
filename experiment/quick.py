"""Ten-minute test loop for the expiring-request design. Same sessions as run3.py, made fast by:
- no playback: sessions run on copies of saved radios, all at once; only the hand-off asks the app (through its
  page, without touching playback) for the account's signed-in radio, so YouTube's answer is the real one;
- a fixed small set: one saved dev radio per request type, 20 tracks after the request (10 in the window, 10 after);
- fit from the simulated listener (Qwen) as it goes, not from the blind judges. Use the judges for reported results.
Hand-off radios and the plain radio's verdicts are cached, so two runs differ only by the change being tested.
usage: python experiment/quick.py [NAME] [--from runs/dev2] [--orders 1,2,...] [--fresh]   -> runs/quick/NAME"""
import argparse, json, pathlib, statistics, sys, threading, time, traceback
from concurrent.futures import ThreadPoolExecutor
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "experiment"))
import run3
from run2 import new_rec, log
from steer.ytm import YTM
from steer.vqueue import VirtualQueue
from steer.tools import facts_for, save_cache, SEARCH_META
import listener as L

N = 20                                  # tracks after the request
ORDERS = [1, 3, 4, 5, 11, 12, 13, 14]   # dev2: one per request type (12 = an album with 12 tracks), plus a second "older"
NULLS = [1, 5]
CACHE = ROOT / "data/quick_cache.json"
_cache = json.loads(CACHE.read_text()) if CACHE.exists() else {"radio": {}, "ref": {}}
_lock = threading.Lock()


class SignedInQueue(VirtualQueue):
    """A copy of a radio whose hand-off radio is the account's real one, read from the app without playing anything."""
    fresh = False

    def radio_tracks(self, video_id, limit=30):
        with _lock:
            hit = None if self.fresh else _cache["radio"].get(video_id)
        if hit is None:
            try:
                hit = YTM().radio_tracks(video_id, 60)
            except Exception:
                hit = []
            if not hit:
                return super().radio_tracks(video_id, limit)        # app not reachable: anonymous radio
            with _lock:
                _cache["radio"][video_id] = hit
        for t in hit:
            SEARCH_META.setdefault(t["videoId"], {"videoId": t["videoId"], "title": t["title"], "artists": t["artist"],
                                                  "album": t.get("album"), "year": t.get("year"), "length": t.get("length")})
        facts_for(hit[:limit])
        return hit[:limit]


def reference_fits(c):
    """The listener's verdicts on the plain radio (what plays with no request acted on). Cached."""
    key = f'{c["order"]}|{c["goal"]}'
    with _lock:
        if key in _cache["ref"]:
            return _cache["ref"][key]
    played, out = [c["anchor"]["artist"]], []
    for t in c["snapshot"][3:3 + N]:
        out.append(L.judge(c["goal"], c["anchor"], t, played)[0]); played.append(t["artist"])
    with _lock:
        _cache["ref"][key] = out
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("name", nargs="?", default=time.strftime("%m%d_%H%M"))
    ap.add_argument("--from", dest="src", default=str(ROOT / "runs/dev2")); ap.add_argument("--orders", default="")
    ap.add_argument("--fresh", action="store_true", help="ask the app for the hand-off radios again")
    a = ap.parse_args()
    SignedInQueue.fresh = a.fresh
    out = ROOT / "runs/quick" / a.name; out.mkdir(parents=True, exist_ok=True)
    combos = {json.loads(l)["order"]: json.loads(l) for l in open(pathlib.Path(a.src) / "combos.jsonl")}
    orders = [int(x) for x in a.orders.split(",")] if a.orders else ORDERS
    T0 = time.time()

    def session(job):
        kind, o = job
        c = combos[o]; row = {"order": o, "seed": c["seed"], "template": c["template"]}
        goal = c["goal"] if kind == "steer" else run3.NULL_GOAL
        rec = new_rec(row, kind, goal, c["anchor"], c["snapshot"])
        try:
            run3.steer_session(SignedInQueue(c["snapshot"], 2), row, goal, c["anchor"], rec, out,
                               n=N if kind == "steer" else 12, listen=kind == "steer")
            if kind == "steer":
                rec["reference_fits"] = reference_fits(c)
        except Exception:
            rec["error"] = traceback.format_exc()[-600:]
        log(f"[{o:2d} {kind}] done in {rec.get('seconds')}s {rec.get('error', '')[-200:]}")
        return rec

    jobs = [("steer", o) for o in orders] + [("null", o) for o in NULLS]
    recs = list(ThreadPoolExecutor(len(jobs)).map(session, jobs))
    (out / "results.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in recs))
    with _lock:
        CACHE.write_text(json.dumps(_cache, ensure_ascii=False))
    save_cache()

    mean = lambda xs: round(statistics.mean(xs), 2) if xs else None
    rows, null = [], []
    for r in recs:
        tr = r["tracks"]
        edits = {"removed": 0, "added": 0}
        for g in r["agent"]:
            for call in g["tool_calls"]:
                k = {"remove_from_queue": "removed", "add_to_queue": "added"}.get(call["tool"])
                if k: edits[k] += len((call.get("args") or {}).get("videoIds") or [])
        if r["side"] == "null":
            null.append({"order": r["order"], **edits, "reseeded": any(g.get("kind") == "handoff" and g.get("added") for g in r["agent"]),
                         "error": bool(r.get("error"))})
            continue
        ref = r.get("reference_fits", [])
        win = [i for i, t in enumerate(tr) if t["phase"] == "steering"]; aft = [i for i, t in enumerate(tr) if t["phase"] == "handoff"]
        rows.append({"order": r["order"], "template": r["template"], "error": bool(r.get("error")),
                     "fit_window": mean([tr[i]["listener_fits"] for i in win]), "radio_at_window": mean([ref[i] for i in win if i < len(ref)]),
                     "fit_after": mean([tr[i]["listener_fits"] for i in aft]), "radio_at_after": mean([ref[i] for i in aft if i < len(ref)]),
                     "window_from_radio": mean([tr[i]["source"] == "radio" for i in win]),
                     "handed_off_at": (aft[0] + 1) if aft else None, "followups": r["followups"],
                     "first_message_s": r["agent"][0]["seconds"] if r["agent"] else None, **edits})
    col = lambda k: [x[k] for x in rows if x[k] is not None]
    summary = {"name": a.name, "minutes": round((time.time() - T0) / 60, 1), "runs": len(rows),
               "fit_while_steering": mean(col("fit_window")), "plain_radio_same_tracks": mean(col("radio_at_window")),
               "handed_off": f'{len(col("fit_after"))} of {len(rows)}',
               "fit_after_handoff": mean(col("fit_after")), "plain_radio_same_tracks_after": mean(col("radio_at_after")),
               "window_tracks_kept_from_radio": mean(col("window_from_radio")), "followups_per_run": mean(col("followups")),
               "null_runs_untouched": f'{sum(x["removed"] + x["added"] == 0 and not x["reseeded"] and not x["error"] for x in null)} of {len(null)}',
               "errors": sum(x["error"] for x in rows + null), "per_run": rows, "null": null}
    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1))
    print(f"\n{'#':>2} {'request':13s} {'fit window':>10} {'(radio)':>8} {'fit after':>9} {'(radio)':>8} {'kept':>5} {'handoff@':>8} {'f-ups':>5}")
    for x in rows:
        f = lambda v: "   -" if v is None else f"{v:.2f}" if isinstance(v, float) else str(v)
        print(f"{x['order']:>2} {x['template']:13s} {f(x['fit_window']):>10} {f(x['radio_at_window']):>8} {f(x['fit_after']):>9} {f(x['radio_at_after']):>8} {f(x['window_from_radio']):>5} {f(x['handed_off_at']):>8} {x['followups']:>5}")
    print(json.dumps({k: v for k, v in summary.items() if k not in ("per_run", "null")}, indent=1))


if __name__ == "__main__":
    main()
