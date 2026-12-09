"""Background research for the judge agents: for every distinct track in a run's judging packets (and the anchor),
gather evidence from outside YouTube Music's own metadata. This only collects evidence; it decides nothing.
The judge agents read it next to their packet (judge/evidence_N.md) and still decide every track themselves.

Per track: web search snippets (what the song is, genre, mood, language, release), the top YouTube comments
(how listeners describe it).
usage: python experiment/research_tracks.py RUN_DIR [EXTRA_RUN_DIR:name ...]"""
import json, pathlib, sys, threading
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from steer.tools import Tools

T = Tools(None, {}, pathlib.Path("/dev/null"))
CACHE_F = pathlib.Path(__file__).resolve().parent.parent / "data/evidence_cache.json"
CACHE = json.loads(CACHE_F.read_text()) if CACHE_F.exists() else {}
LOCK = threading.Lock()


_EX = ThreadPoolExecutor(32)


def _timed(fn, *a, limit=20, **k):
    """Run one lookup with a hard time limit (some comment and search fetches hang)."""
    f = _EX.submit(fn, *a, **k)
    try:
        return f.result(timeout=limit)
    except Exception:
        return {}


def evidence(t):
    vid = t.get("videoId")
    if vid in CACHE:
        return CACHE[vid]
    title, artist = t.get("title") or "", t.get("artist") or ""
    e = {}
    if title and title != "?":
        r = _timed(T.web_search, f"{title} {artist} song", n=4)
        e["web"] = [f'{x["title"]}: {x["snippet"]}' for x in r.get("results", [])][:4]
    c = _timed(T.get_comments, vid, n=6) if vid else {}
    e["top_comments"] = [x["text"][:160].replace("\n", " ") for x in c.get("comments", [])][:6]
    with LOCK:
        CACHE[vid] = e
        if len(CACHE) % 50 == 0:
            CACHE_F.write_text(json.dumps(CACHE, ensure_ascii=False))
    return e


def main(run_dir, extras=()):
    run = pathlib.Path(run_dir)
    combos = {json.loads(l)["order"]: json.loads(l) for l in open(run / "combos.jsonl")}
    tracks = {o: [c["anchor"]] + c.get("reference", []) for o, c in combos.items()}
    files = [run / "results.jsonl"] + [pathlib.Path(e.split(":")[0]) / "results.jsonl" for e in extras]
    for f in files:
        for l in open(f):
            r = json.loads(l)
            if r["order"] in tracks:
                tracks[r["order"]] += r["tracks"]
    uniq = {}
    for o, ts in tracks.items():
        for t in ts:
            uniq.setdefault(t["videoId"], t)
    print(f"researching {len(uniq)} distinct tracks", flush=True)
    with ThreadPoolExecutor(8) as ex:
        ev = dict(zip(uniq, ex.map(evidence, uniq.values())))
    CACHE_F.write_text(json.dumps(CACHE, ensure_ascii=False))
    for o, ts in tracks.items():
        seen, out = set(), [f"# Background evidence, combination {o}",
                            "Collected automatically from web search and YouTube comments. It can be wrong or "
                            "about a different song with the same name: weigh it, don't trust it blindly.\n"]
        for t in ts:
            if t["videoId"] in seen:
                continue
            seen.add(t["videoId"]); e = ev.get(t["videoId"], {})
            out.append(f'## "{t.get("title")}" by {t.get("artist")} (videoId {t["videoId"]})')
            for w in e.get("web", []):
                out.append("- web: " + w)
            for c in e.get("top_comments", []):
                out.append("- comment: " + c)
            out.append("")
        (run / "judge" / f"evidence_{o}.md").write_text("\n".join(out))
    print("wrote evidence files", flush=True)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2:])
