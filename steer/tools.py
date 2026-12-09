"""Steer's tools. Each tool is a plain function plus an OpenAI tool schema."""
import csv, html, json, pathlib, re, threading, time, urllib.parse
from concurrent.futures import ThreadPoolExecutor
import httpx
from ytmusicapi import YTMusic

ROOT = pathlib.Path(__file__).resolve().parent.parent
UA = {"User-Agent": "steer-course-project/0.1"}
_yt = YTMusic()
_ai = None


BROWSER_UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"


_SEARCH_DOWN_UNTIL = 0.0


def _strip(x):
    return html.unescape(re.sub(r"<.*?>", "", x or "")).strip()


def _ai_names():
    global _ai
    if _ai is None:
        with open(ROOT / "data/ai_artists.csv") as f:
            _ai = {r["artist"].strip().lower() for r in csv.DictReader(f)}
    return _ai


def _song(t):
    return {"videoId": t.get("videoId"), "title": t.get("title"),
            "artists": ", ".join(a["name"] for a in t.get("artists") or []),
            "album": (t.get("album") or {}).get("name") if isinstance(t.get("album"), dict) else t.get("album"),
            "year": t.get("year"), "length": t.get("duration") or t.get("length")}


SEARCH_META = {}   # videoId -> song dict from search / related results (title, artists, album, ...)
_cache_lock = threading.Lock()
_CACHE_PATH = ROOT / "data/track_cache.json"
_cache = json.loads(_CACHE_PATH.read_text()) if _CACHE_PATH.exists() else {}


def _lang(text):
    """Rough script mix of lyrics, to say what language they're in."""
    t = re.sub(r"\s", "", text or "")
    if not t:
        return None
    n = len(t)
    hangul = sum("\uac00" <= c <= "\ud7a3" for c in t) / n
    kana = sum("\u3040" <= c <= "\u30ff" for c in t) / n
    han = sum("\u4e00" <= c <= "\u9fff" for c in t) / n
    latin = sum(c.isascii() and c.isalpha() for c in t) / n
    parts = [(hangul, "Korean"), (kana, "Japanese"), (han, "Chinese characters"), (latin, "Latin script (English or other)")]
    return ", ".join(f"{name} {round(v*100)}%" for v, name in sorted(parts, reverse=True) if v >= 0.05)


def track_facts(video_id, title=None, artist=None):
    """Facts about one track from YouTube Music (details, lyrics) and the AI-artist list. Cached."""
    with _cache_lock:
        if video_id in _cache:
            return _cache[video_id]
    m = SEARCH_META.get(video_id, {})
    f = {"videoId": video_id, "title": title or m.get("title"), "artist": artist or m.get("artists")}
    try:
        w = _yt.get_watch_playlist(videoId=video_id, limit=1)
        tr = (w.get("tracks") or [{}])[0]
        f["title"] = tr.get("title") or f["title"]
        f["artist"] = ", ".join(a["name"] for a in tr.get("artists") or []) or f["artist"]
        f["album"] = (tr.get("album") or {}).get("name")
        f["length"] = tr.get("length")
        f["year"] = tr.get("year")
        lyr = _yt.get_lyrics(w["lyrics"]) if w.get("lyrics") else None
        text = (lyr or {}).get("lyrics") or ""
        f["lyrics_language"] = _lang(text) if text else "no lyrics found"
        f["lyrics_start"] = " / ".join([l for l in text.splitlines() if l.strip()][:4])[:300]
    except Exception as e:
        f["error"] = str(e)[:100]
    try:
        s = _yt.get_song(video_id)
        mf = s.get("microformat", {}).get("microformatDataRenderer", {})
        f["upload_date"] = (mf.get("uploadDate") or "")[:10]
        f["video_type"] = s.get("videoDetails", {}).get("musicVideoType")
    except Exception:
        pass
    f["ai_listed_artist"] = any(a.strip().lower() in _ai_names() for a in (f.get("artist") or "").split(","))
    with _cache_lock:
        _cache[video_id] = f
    return f


def save_cache():
    with _cache_lock:
        _CACHE_PATH.write_text(json.dumps(_cache, ensure_ascii=False))


_pool = ThreadPoolExecutor(8)


def facts_for(tracks):
    """tracks: list of dicts with videoId/title/artist. Fetched in parallel."""
    return list(_pool.map(lambda t: track_facts(t["videoId"], t.get("title"), t.get("artist")), tracks))


def _with_facts(songs):
    """Attach the key facts (lyrics language, first lines, upload date, AI flag) to search results, fetched in parallel."""
    fs = facts_for([{"videoId": x["videoId"], "title": x.get("title"), "artist": x.get("artists")} for x in songs])
    keep = ("lyrics_language", "upload_date", "ai_listed_artist")
    out = []
    for x, f in zip(songs, fs):
        y = {k: v for k, v in x.items() if v not in (None, "")}
        y.update({k: f.get(k) for k in keep if f.get(k) not in (None, "", False)})
        if f.get("lyrics_start"):
            y["lyrics_start"] = f["lyrics_start"][:60]
        out.append(y)
    return out


class Tools:
    def __init__(self, ytm, session, notes_path):
        self.y, self.session, self.notes_path = ytm, session, pathlib.Path(notes_path)
        self.calls = []
        self.seen = {}   # videoId -> artists, from search/related results, for the AI-artist guard
        self.horizon = None   # set by the agent: limits queue edits to the window a request opened (steer/horizon.py)
        self.added = set()    # videoIds Steer put in the queue

    # ---------- queue
    def get_queue(self, n=12):
        items, cur = self.y.queue()
        if cur is None:
            return {"now_playing": None, "upcoming": []}
        if self.horizon is not None:
            n = min(n, self.horizon.reach())
        up = [{"position": i - cur, "videoId": t["videoId"], "title": t["title"], "artist": t["artist"],
               "album": t["album"], "year": t["year"], "length": t["length"]}
              for i, t in enumerate(items[cur + 1: cur + 1 + n], start=cur + 1)]
        now = items[cur]
        return {"now_playing": {k: now[k] for k in ("videoId", "title", "artist", "album", "length")}, "upcoming": up}

    def remove_from_queue(self, videoIds):
        removed, outside = [], []
        for vid in videoIds:
            items, cur = self.y.queue()
            idx = next((i for i, t in enumerate(items) if t["videoId"] == vid and (cur is None or i > cur)), None)
            if idx is not None and self.horizon is not None and idx - (cur or 0) > self.horizon.reach():
                outside.append(vid); continue           # past the window: that part of the queue is YouTube's
            if idx is not None:
                self.y.remove(idx); removed.append(vid)
                if self.horizon is not None: self.horizon.edits += 1
                if not getattr(self.y, 'virtual', False): time.sleep(0.3)
        out = {"removed": removed, "not_found": [v for v in videoIds if v not in removed and v not in outside]}
        if outside: out["refused_outside_your_window"] = outside
        return out

    def add_to_queue(self, videoIds):
        over = []
        if self.horizon is not None:
            if not self.horizon.open:
                return {"error": "The request has expired: the queue is YouTube Music's radio again. You can only "
                                 "remove tracks that break a standing rule."}
            items, cur = self.y.queue()
            ahead = sum(t["videoId"] in self.added for t in items[(cur or 0) + 1: (cur or 0) + 1 + self.horizon.left])
            room = max(0, self.horizon.left - ahead)    # Steer's own tracks never fill more than the window
            videoIds = list(dict.fromkeys(videoIds))
            videoIds, over = videoIds[:room], videoIds[room:]
        ai = _ai_names()
        blocked = [v for v in videoIds if any(a.strip().lower() in ai for a in self.seen.get(v, "").split(","))]
        videoIds = [v for v in videoIds if v not in blocked]
        unknown = [v for v in videoIds if v not in SEARCH_META and not (track_facts(v).get("title"))]
        videoIds = [v for v in videoIds if v not in unknown]
        items, cur = self.y.queue()
        have = {t["videoId"] for t in items[: (cur or 0) + 1]} | {t["videoId"] for t in items[(cur or 0) + 1: (cur or 0) + 30]}
        # the same song often has several videoIds (album, single, video): treat a matching title + artist as a repeat
        def name(v):
            m = SEARCH_META.get(v) or {}
            f = {} if m.get("title") else track_facts(v)
            return ((m.get("title") or f.get("title") or v).strip().lower(), (m.get("artists") or f.get("artist") or "").split(",")[0].strip().lower())
        names = {((t["title"] or "").strip().lower(), (t["artist"] or "").split(",")[0].strip().lower())
                 for t in items[: (cur or 0) + 31]}
        fresh = []
        for v in dict.fromkeys(videoIds):
            if v in have or name(v) in names:
                continue
            names.add(name(v)); fresh.append(v)
        dupes = [v for v in videoIds if v not in fresh]
        videoIds = fresh
        for vid in reversed(videoIds):          # each insert goes right after the current track
            self.y.add(vid); self.added.add(vid)
            if self.horizon is not None: self.horizon.edits += 1
            if not getattr(self.y, 'virtual', False): time.sleep(0.4)
        out = {"added_next": videoIds}
        if over: out["not_added_window_full"] = over
        if blocked: out["refused_ai_artists"] = blocked
        if dupes: out["skipped_already_played_or_queued"] = dupes
        if unknown: out["refused_unknown_ids"] = unknown + ["(only use videoIds returned by a tool)"]
        return out

    def move_in_queue(self, videoId, to_position):
        items, cur = self.y.queue()
        idx = next((i for i, t in enumerate(items) if t["videoId"] == videoId and i > cur), None)
        if idx is None:
            return {"error": "not in upcoming queue"}
        if self.horizon is not None and max(idx - cur, to_position) > self.horizon.left:
            return {"error": "outside your window"}
        self.y.move(idx, cur + to_position)
        return {"moved": videoId, "to_position": to_position}

    # ---------- discovery
    def search_songs(self, query, limit=8):
        try:
            r = _yt.search(query, filter="songs", limit=limit)[:limit]
        except Exception as e:
            return {"error": str(e)}
        out = [_song(t) for t in r if t.get("videoId")]
        for x in out: self.seen[x["videoId"]] = x["artists"]; SEARCH_META[x["videoId"]] = x
        return {"results": _with_facts(out)}

    def get_related(self, videoId, limit=20):
        try:
            w = _yt.get_watch_playlist(videoId=videoId, radio=True, limit=limit)
        except Exception as e:
            return {"error": str(e)}
        out = [_song(t) for t in w["tracks"][1:limit + 1] if t.get("videoId")]
        for x in out: self.seen[x["videoId"]] = x["artists"]; SEARCH_META[x["videoId"]] = x
        return {"related": _with_facts(out)}

    def _track_ids(self, videoId):
        """The artist ids and album id of a track, from YouTube Music itself (no name guessing)."""
        tr = _yt.get_watch_playlist(videoId, limit=1)["tracks"][0]
        return [a for a in tr.get("artists") or [] if a.get("id")], (tr.get("album") or {}).get("id")

    def get_artist(self, name=None, videoId=None):
        """An artist's songs (up to 50), albums and singles. Pass videoId of one of their tracks to get exactly
        that track's artist (best: names are ambiguous), or a name."""
        try:
            if videoId:
                arts, _ = self._track_ids(videoId)
                if not arts:
                    return {"error": "no artist id for that track"}
                aid = arts[0]["id"]
            else:
                a = _yt.search(name, filter="artists", limit=1)
                if not a:
                    return {"error": "artist not found"}
                aid = a[0]["browseId"]
            d = _yt.get_artist(aid)
            sec = d.get("songs") or {}
            raw = sec.get("results") or []
            if sec.get("browseId"):
                try:
                    raw = _yt.get_playlist(sec["browseId"], limit=50).get("tracks") or raw
                except Exception:
                    pass
        except Exception as e:
            return {"error": str(e)[:200]}
        songs = [_song(t) for t in raw[:50] if t.get("videoId")]
        for x in songs: self.seen[x["videoId"]] = x["artists"]; SEARCH_META[x["videoId"]] = x
        albums = [{"title": x.get("title"), "year": x.get("year"), "browseId": x.get("browseId")} for x in ((d.get("albums") or {}).get("results") or [])[:10]]
        singles = [{"title": x.get("title"), "year": x.get("year"), "browseId": x.get("browseId")} for x in ((d.get("singles") or {}).get("results") or [])[:10]]
        return {"name": d.get("name"), "description": (d.get("description") or "")[:300],
                "songs": [{k: v for k, v in x.items() if v} for x in songs], "albums": albums, "singles": singles}

    def get_album_tracks(self, query=None, videoId=None, browseId=None):
        """An album / single / OST's tracks. Pass videoId of a track to get exactly the album it is on, a browseId
        from get_artist, or a name query (include the artist or drama name)."""
        others = []
        try:
            if videoId:
                _, browseId = self._track_ids(videoId)
                if not browseId:
                    return {"error": "that track has no album on YouTube Music"}
            if not browseId:
                hits = _yt.search(query, filter="albums", limit=3)
                if not hits:
                    return {"error": "no album found"}
                browseId = hits[0]["browseId"]
                others = [{"title": h.get("title"), "artists": ", ".join(a["name"] for a in h.get("artists") or []), "year": h.get("year"), "browseId": h.get("browseId")} for h in hits[1:]]
            al = _yt.get_album(browseId)
        except Exception as e:
            return {"error": str(e)[:200]}
        tracks = []
        for t in al.get("tracks", []):
            if not t.get("videoId"):
                continue
            x = {"videoId": t["videoId"], "title": t.get("title"), "artists": ", ".join(a["name"] for a in t.get("artists") or []),
                 "album": al.get("title"), "year": al.get("year"), "length": t.get("duration")}
            self.seen[x["videoId"]] = x["artists"]; SEARCH_META[x["videoId"]] = x; tracks.append(x)
        out = {"album": al.get("title"), "artist": ", ".join(a["name"] for a in al.get("artists") or []), "year": al.get("year"),
               "type": al.get("type"), "track_count": len(tracks), "tracks": tracks, "other_matches": others}
        if len(tracks) < 4:
            out["note"] = (f"Only {len(tracks)} playable track(s) on YouTube Music. Queue them, then the closest same-source "
                           "tracks by the same artist; do not substitute another artist's album.")
        return out

    def check_ai_artist(self, artists):
        s = _ai_names()
        return {a: (a.strip().lower() in s) for a in artists}

    def musicbrainz_lookup(self, artist, title):
        q = f'recording:"{title}" AND artist:"{artist}"'
        try:
            r = httpx.get("https://musicbrainz.org/ws/2/recording", params={"query": q, "fmt": "json", "limit": 3},
                          headers=UA, timeout=20).json()
        except Exception as e:
            return {"error": str(e)}
        out = []
        for rec in r.get("recordings", [])[:3]:
            out.append({"title": rec.get("title"), "artist": " ".join(c.get("name", "") for c in rec.get("artist-credit", [])),
                        "first_release_date": rec.get("first-release-date"),
                        "tags": [t["name"] for t in rec.get("tags", [])][:10],
                        "releases": [x.get("title") for x in rec.get("releases", [])][:5]})
        time.sleep(1)  # MusicBrainz asks for <= 1 request/s
        return {"recordings": out}

    def get_lyrics(self, artist, title):
        try:
            r = httpx.get("https://lrclib.net/api/search", params={"artist_name": artist, "track_name": title},
                          headers=UA, timeout=20).json()
        except Exception as e:
            return {"error": str(e)}
        if not r:
            return {"lyrics": None, "instrumental": None}
        x = r[0]
        return {"instrumental": x.get("instrumental"), "lyrics": (x.get("plainLyrics") or "")[:1200]}

    def inspect_tracks(self, videoIds):
        """Facts for several tracks at once: lyrics language and first lines, year/upload date, length, AI-list check."""
        return {"tracks": facts_for([{"videoId": v} for v in videoIds[:12]])}

    def wikipedia(self, query):
        try:
            r = httpx.get("https://en.wikipedia.org/w/api.php", headers=UA, timeout=15, params={
                "action": "query", "generator": "search", "gsrsearch": query, "gsrlimit": 2, "prop": "extracts",
                "exintro": 1, "explaintext": 1, "exchars": 700, "format": "json"}).json()
        except Exception as e:
            return {"error": str(e)}
        pages = sorted((r.get("query") or {}).get("pages", {}).values(), key=lambda p: p.get("index", 9))
        return {"pages": [{"title": p["title"], "intro": p.get("extract", "")} for p in pages]}

    def web_search(self, query, n=5):
        """General web search: song meanings, moods, genres, scenes, reviews, release info."""
        n = min(int(n), 8)
        global _SEARCH_DOWN_UNTIL
        if time.time() < _SEARCH_DOWN_UNTIL:            # engines are refusing us: fail fast instead of waiting
            return {"results": [], "note": "web search unavailable right now; decide from the other tools"}
        try:                                            # Bing's HTML results page
            r = httpx.get("https://www.bing.com/search", params={"q": query, "setlang": "en"}, timeout=8,
                          follow_redirects=True, headers={"User-Agent": BROWSER_UA, "Accept-Language": "en-US,en;q=0.9"})
            out = []
            for b in re.findall(r'<li class="b_algo".*?</li>', r.text, re.S)[:n]:
                h = re.search(r"<h2.*?>(.*?)</h2>", b, re.S); p_ = re.search(r"<p[^>]*>(.*?)</p>", b, re.S)
                u = re.search(r'<a [^>]*href="(http[^"]+)"', b)
                out.append({"title": _strip(h.group(1)) if h else "", "url": u.group(1) if u else "",
                            "snippet": _strip(p_.group(1))[:300] if p_ else ""})
            words = [w for w in re.findall(r"\w+", query.lower()) if len(w) > 2]
            need = min(2, len(words))
            hits = sum(sum(w in (o["title"] + " " + o["snippet"]).lower() for w in set(words)) >= need for o in out)
            if out and hits >= max(1, len(out) // 2):     # Bing sometimes serves unrelated filler to bots
                return {"results": out}
        except Exception:
            pass
        try:                                            # fallback: other engines through ddgs
            from ddgs import DDGS
            r = DDGS(timeout=6).text(query, max_results=n)
            return {"results": [{"title": x.get("title"), "url": x.get("href"), "snippet": (x.get("body") or "")[:300]} for x in r]}
        except Exception as e:
            _SEARCH_DOWN_UNTIL = time.time() + 120
            return {"results": [], "note": "web search unavailable right now; decide from the other tools"}

    def get_comments(self, videoId, n=12):
        """Top YouTube comments on a track: how listeners describe its mood, scene and context."""
        try:
            from youtube_comment_downloader import YoutubeCommentDownloader, SORT_BY_POPULAR
            it = YoutubeCommentDownloader().get_comments_from_url(f"https://www.youtube.com/watch?v={videoId}", sort_by=SORT_BY_POPULAR)
            out = []
            for c in it:
                out.append({"likes": c.get("votes"), "text": (c.get("text") or "")[:220]})
                if len(out) >= min(int(n), 20):
                    break
        except Exception as e:
            return {"error": str(e)[:200]}
        return {"comments": out}

    # ---------- session and memory
    def get_session_history(self):
        return {"played": self.session.get("played", [])[-30:], "skipped": self.session.get("skipped", [])[-30:]}

    def set_rule(self, text):
        if self.horizon is None:
            return self.save_note(text)
        self.horizon.rules.append(text)
        return {"rules": self.horizon.rules}

    def _notes(self):
        return json.loads(self.notes_path.read_text()) if self.notes_path.exists() else []

    def save_note(self, text):
        n = self._notes(); nid = (max([x["id"] for x in n]) + 1) if n else 1
        n.append({"id": nid, "text": text, "at": time.strftime("%Y-%m-%d %H:%M")})
        self.notes_path.write_text(json.dumps(n, ensure_ascii=False, indent=1))
        return {"saved": nid}

    def read_notes(self):
        return {"notes": self._notes()}

    def delete_note(self, id):
        n = [x for x in self._notes() if x["id"] != id]
        self.notes_path.write_text(json.dumps(n, ensure_ascii=False, indent=1))
        return {"deleted": id}

    # ---------- dispatch
    def call(self, name, args):
        fn = getattr(self, name, None)
        if fn is None or name.startswith("_") or name == "call":
            return {"error": f"unknown tool {name}"}
        t = time.time()
        try:
            out = fn(**args)
        except Exception as e:
            out = {"error": f"{type(e).__name__}: {e}"}
        self.calls.append({"tool": name, "args": args, "s": round(time.time() - t, 2)})
        return out


def _fn(name, desc, props=None, req=None):
    return {"type": "function", "function": {"name": name, "description": desc,
            "parameters": {"type": "object", "properties": props or {}, "required": req or []}}}

S = {"type": "string"}
L = {"type": "array", "items": {"type": "string"}}
SCHEMAS = [
    _fn("get_queue", "Now playing and the upcoming tracks in the user's queue (position 1 = next).", {"n": {"type": "integer"}}),
    _fn("remove_from_queue", "Remove upcoming tracks from the queue.", {"videoIds": L}, ["videoIds"]),
    _fn("add_to_queue", "Insert tracks to play next, in the given order.", {"videoIds": L}, ["videoIds"]),
    _fn("move_in_queue", "Move an upcoming track to a position (1 = next).", {"videoId": S, "to_position": {"type": "integer"}}, ["videoId", "to_position"]),
    _fn("search_songs", "Search YouTube Music for songs. Returns videoIds you can add.", {"query": S, "limit": {"type": "integer"}}, ["query"]),
    _fn("get_related", "Songs related to a song (its YouTube Music radio).", {"videoId": S, "limit": {"type": "integer"}}, ["videoId"]),
    _fn("get_artist", "An artist's songs (up to 50, with videoIds), albums and singles. Give videoId of one of their tracks to get exactly that artist (names are ambiguous), or a name.", {"name": S, "videoId": S}),
    _fn("get_album_tracks", "Tracks of an album, single or OST, with videoIds. Give videoId of a track to get exactly the album it is on, or browseId from get_artist, or a name query (include artist or drama name).", {"query": S, "videoId": S, "browseId": S}),
    _fn("check_ai_artist", "Check artist names against a community list of ~11k AI-generated music artists.", {"artists": L}, ["artists"]),
    _fn("musicbrainz_lookup", "MusicBrainz facts for a recording: first release date, tags (genre/mood), releases.", {"artist": S, "title": S}, ["artist", "title"]),
    _fn("get_lyrics", "Lyrics for a song, and whether it is instrumental.", {"artist": S, "title": S}, ["artist", "title"]),
    _fn("inspect_tracks", "Facts for up to 12 tracks at once (fast, parallel): lyrics language and first lines, release year / upload date, length, whether the artist is on the AI list.", {"videoIds": L}, ["videoIds"]),
    _fn("wikipedia", "Search English Wikipedia; returns the intros of the top pages (artists, dramas, albums, songs).", {"query": S}, ["query"]),
    _fn("web_search", "Web search: what a song is about, its mood, genre, tempo, scene, reviews, release info, similar artists.", {"query": S, "n": {"type": "integer"}}, ["query"]),
    _fn("get_comments", "Top YouTube comments on a track: how listeners describe its mood, scene and feel.", {"videoId": S, "n": {"type": "integer"}}, ["videoId"]),
    _fn("get_session_history", "Tracks played and skipped this listening session."),
    _fn("set_rule", "Record a standing rule, only when the user's own message forbids something for good (e.g. 'no live versions', 'no explicit lyrics'). Use their words. Never for a request about what to hear next.", {"text": S}, ["text"]),
    _fn("save_note", "Save a note about the user's taste or wishes, to remember later.", {"text": S}, ["text"]),
    _fn("read_notes", "Read saved notes about the user."),
    _fn("delete_note", "Delete a saved note that no longer applies.", {"id": {"type": "integer"}}, ["id"]),
]
