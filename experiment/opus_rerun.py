"""Rerun the Opus filter arm of the poster run with an app-faithful refill: when its filtering empties the queue, the
ORIGINAL seed's radio carries on (fetched again, signed in). run_poster.py's Opus arm instead refilled from the track
now playing, which re-seeds the radio from a track that already passed the filter (a stronger baseline).
usage: python experiment/opus_rerun.py runs/poster      -> runs/poster_opus_seed/results.jsonl (scenarios not yet there)"""
import json, pathlib, sys, threading, traceback
from concurrent.futures import ThreadPoolExecutor
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "experiment"))
import run2 as R
from run2 import new_rec, log
from steer.ytm import YTM
from steer.vqueue import VirtualQueue
from steer.tools import save_cache

N = 20
R.SCORED = N


class SeedRadioQueue(VirtualQueue):
    def _top_up(self):
        if len(self.items) - 1 - self.cur >= 5 or getattr(self, "_tries", 0) >= 8:
            return
        self._tries = getattr(self, "_tries", 0) + 1
        try:
            have = {t["videoId"] for t in self.items}
            for t in YTM().radio_tracks(self.items[0]["videoId"], 60):      # items[0] is the seed song
                if t["videoId"] not in have:
                    self.items.append(dict(t, selected=False))
        except Exception:
            pass

    def queue(self):
        self._top_up(); return super().queue()

    def next(self):
        self._top_up(); super().next()


R.VirtualQueue = SeedRadioQueue


def main(run):
    run = pathlib.Path(run); out = pathlib.Path(str(run) + "_opus_seed"); out.mkdir(exist_ok=True)
    resf = out / "results.jsonl"
    done = {json.loads(l)["order"] for l in open(resf)} if resf.exists() else set()
    combos = [json.loads(l) for l in open(run / "combos.jsonl")]
    lock = threading.Lock()

    def job(c):
        row = {"order": c["order"], "seed": c["seed"], "template": c["template"]}
        rec = new_rec(row, "frontier", c["goal"], c["anchor"], c["snapshot"])
        try:
            R.frontier_run(row, c["snapshot"], c["goal"], c["anchor"], rec)
            for i in range(1, len(rec["tracks"])):
                if rec["tracks"][i]["videoId"] == rec["tracks"][i - 1]["videoId"]:
                    rec["note"] = f"radio ran out after {i} tracks"; rec["tracks"] = rec["tracks"][:i]; break
        except Exception:
            rec["error"] = traceback.format_exc()[-500:]
        with lock, open(resf, "a") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        log(f"[{c['order']:2d} opus-seed] {len(rec['tracks'])} tracks, listener fit {sum(t['listener_fits'] for t in rec['tracks'])} {rec.get('note', '')} {rec.get('error', '')[-120:]}")

    list(ThreadPoolExecutor(4).map(job, [c for c in combos if c["order"] not in done]))
    save_cache()


if __name__ == "__main__":
    main(sys.argv[1])
