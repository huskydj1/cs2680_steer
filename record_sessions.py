"""Record YouTube Music radio sessions for offline replay (signed out; ~1 request/s).
usage: python record_sessions.py data/seeds.txt data/sessions.jsonl [--n 50]
Each output line: {"seed_query", "seed": {...}, "tracks": [ {videoId,title,artists,album,length,year?,videoType}... ]}
Already-recorded seeds are skipped, so the script can be rerun."""
import json, sys, time, argparse
from ytmusicapi import YTMusic

def slim(t):
    return {"videoId": t.get("videoId"), "title": t.get("title"),
            "artists": [a["name"] for a in t.get("artists") or []],
            "album": (t.get("album") or {}).get("name"), "length": t.get("length"),
            "year": t.get("year"), "videoType": t.get("videoType")}

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("seeds"); ap.add_argument("out"); ap.add_argument("--n", type=int, default=50)
    a = ap.parse_args()
    yt = YTMusic()
    done = set()
    try:
        done = {json.loads(l)["seed_query"] for l in open(a.out)}
    except FileNotFoundError:
        pass
    queries = [l.strip() for l in open(a.seeds) if l.strip() and not l.startswith("#")]
    with open(a.out, "a") as f:
        for q in queries:
            if q in done: continue
            try:
                s = yt.search(q, filter="songs", limit=1)[0]; time.sleep(1)
                w = yt.get_watch_playlist(videoId=s["videoId"], radio=True, limit=a.n); time.sleep(1)
            except Exception as e:
                print(f"FAIL {q}: {e}", flush=True); time.sleep(5); continue
            rec = {"seed_query": q, "seed": slim(s), "recorded_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                   "tracks": [slim(t) for t in w["tracks"]][: a.n]}
            f.write(json.dumps(rec, ensure_ascii=False) + "\n"); f.flush()
            print(f"ok {q}: {s['title']} / {rec['seed']['artists']} -> {len(rec['tracks'])} tracks", flush=True)

if __name__ == "__main__":
    main()
