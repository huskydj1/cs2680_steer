"""Client for the YouTube Music desktop app (pear-desktop).
- REST: the app's API Server plugin on 127.0.0.1:26538 (token in .ytm_token).
- CDP: the app launched with --remote-debugging-port=9333, used only to open a song's radio
  (the REST API has no 'start radio' call)."""
import json, time, pathlib, asyncio
import httpx, websockets

ROOT = pathlib.Path(__file__).resolve().parent.parent
API = "http://127.0.0.1:26538/api/v1"
CDP = "http://127.0.0.1:9333"


# Runs inside the app page: asks YouTube Music for the radio of a song with the page's own sign-in.
_RADIO_JS = r"""
(async (vid) => {
  const cfg = (window.ytcfg && ytcfg.data_) || {};
  const sap = (document.cookie.match(/(?:^|; )(?:__Secure-3PAPISID|SAPISID)=([^;]+)/) || [])[1];
  const h = {'Content-Type': 'application/json', 'X-Origin': location.origin, 'X-Goog-AuthUser': String(cfg.SESSION_INDEX || 0)};
  if (sap) {
    const ts = Math.floor(Date.now() / 1000);
    const d = await crypto.subtle.digest('SHA-1', new TextEncoder().encode(ts + ' ' + sap + ' ' + location.origin));
    h['Authorization'] = 'SAPISIDHASH ' + ts + '_' + [...new Uint8Array(d)].map(b => b.toString(16).padStart(2, '0')).join('');
  }
  const r = await fetch('/youtubei/v1/next?prettyPrint=false', {method: 'POST', credentials: 'include', headers: h,
    body: JSON.stringify({context: cfg.INNERTUBE_CONTEXT, videoId: vid, playlistId: 'RDAMVM' + vid, isAudioOnly: true,
                          enablePersistentPlaylistPanel: true, tunerSettingValue: 'AUTOMIX_SETTING_NORMAL'})});
  const j = await r.json();
  let items = [];
  const walk = (o) => { if (!o || typeof o !== 'object' || items.length) return;
    if (o.playlistPanelRenderer && o.playlistPanelRenderer.contents) { items = o.playlistPanelRenderer.contents; return; }
    for (const k in o) walk(o[k]); };
  walk(j);
  return JSON.stringify(items);
})(%s)
"""


def _runs(x):
    return "".join(r.get("text", "") for r in (x or {}).get("runs", []))


def _parse_item(it):
    r = it.get("playlistPanelVideoRenderer") or (it.get("playlistPanelVideoWrapperRenderer") or {}).get(
        "primaryRenderer", {}).get("playlistPanelVideoRenderer")
    if not r:
        return None
    byline = _runs(r.get("longBylineText"))
    parts = [p.strip() for p in byline.split("•")]
    return {"videoId": r.get("videoId"), "title": _runs(r.get("title")),
            "artist": parts[0] if parts else "", "album": parts[1] if len(parts) > 2 else None,
            "year": parts[-1] if len(parts) > 2 and parts[-1].isdigit() else None,
            "length": _runs(r.get("lengthText")), "selected": bool(r.get("selected"))}


class YTM:
    def __init__(self):
        self.h = {"Authorization": "Bearer " + (ROOT / ".ytm_token").read_text().strip()}
        self.c = httpx.Client(timeout=30)

    def _get(self, p):
        for k in range(3):                      # the app's API sometimes stalls for a while; retry
            try:
                r = self.c.get(API + p, headers=self.h, timeout=12 if k < 2 else 30); r.raise_for_status()
                return r.json() if r.content else None
            except httpx.TimeoutException:
                if k == 2:
                    raise
                time.sleep(2)

    def _post(self, p, body=None):
        r = self.c.post(API + p, headers=self.h, json=body); r.raise_for_status()
        return r.json() if r.content else None

    # --- reading
    def song(self):
        return self._get("/song")

    def queue(self):
        """List of tracks in the queue (dicts) and the index of the playing one."""
        q = self._get("/queue") or {}
        items = [_parse_item(i) for i in q.get("items", [])]
        items = [i for i in items if i]
        cur = next((k for k, i in enumerate(items) if i["selected"]), None)
        return items, cur

    def like_state(self):
        return (self._get("/like-state") or {}).get("state")

    # --- acting
    def next(self): self._post("/next")
    def like(self): self._post("/like")
    def dislike(self): self._post("/dislike")
    def pause(self): self._post("/pause")
    def play(self): self._post("/play")
    def set_volume(self, v): self._post("/volume", {"volume": v})

    def remove(self, index):
        r = self.c.delete(f"{API}/queue/{index}", headers=self.h); r.raise_for_status()

    def add(self, video_id, after_current=True, by_steer=True):
        self._post("/queue", {"videoId": video_id,
                              "insertPosition": "INSERT_AFTER_CURRENT_VIDEO" if after_current else "INSERT_AT_END"})

    def set_index(self, index):
        r = self.c.patch(f"{API}/queue", headers=self.h, json={"index": index}); r.raise_for_status()

    def wait_song(self, video_id, timeout=8):
        end = time.time() + timeout
        while time.time() < end:
            if (self.song() or {}).get("videoId") == video_id:
                return True
            time.sleep(0.3)
        return False

    def wait_queue(self, min_len=20, timeout=12):
        end = time.time() + timeout
        while time.time() < end:
            items, cur = self.queue()
            if len(items) >= min_len and cur is not None:
                return items, cur
            time.sleep(0.5)
        return self.queue()

    def move(self, index, to_index):
        r = self.c.patch(f"{API}/queue/{index}", headers=self.h, json={"toIndex": to_index}); r.raise_for_status()

    def search(self, query):
        return self._post("/search", {"query": query})

    # --- radio via CDP
    def radio_tracks(self, video_id, limit=30):
        """The signed-in account's radio for a song, read through the app's own page (so it is the user's
        personalised radio) without touching playback. Returns track dicts; [] if the app can't be asked."""
        page = next(t for t in httpx.get(CDP + "/json").json()
                    if t["type"] == "page" and "music.youtube.com" in t["url"])
        from websockets.sync.client import connect
        with connect(page["webSocketDebuggerUrl"], max_size=None) as ws:
            ws.send(json.dumps({"id": 1, "method": "Runtime.evaluate", "params": {
                "expression": _RADIO_JS % json.dumps(video_id), "awaitPromise": True, "returnByValue": True}}))
            end = time.time() + 20
            while time.time() < end:
                m = json.loads(ws.recv(timeout=20))
                if m.get("id") == 1:
                    val = (m.get("result", {}).get("result", {}) or {}).get("value")
                    items = json.loads(val) if val else []
                    break
            else:
                items = []
        out = []
        for it in items:
            t = _parse_item(it)
            if t and t["videoId"] and t["videoId"] != video_id and t["videoId"] not in {o["videoId"] for o in out}:
                out.append(t)
        return out[:limit]

    def start_radio(self, video_id, wait=0):
        url = f"https://music.youtube.com/watch?v={video_id}&list=RDAMVM{video_id}"
        page = next(t for t in httpx.get(CDP + "/json").json()
                    if t["type"] == "page" and "music.youtube.com" in t["url"])

        async def go():
            async with websockets.connect(page["webSocketDebuggerUrl"], max_size=None) as ws:
                await ws.send(json.dumps({"id": 1, "method": "Page.navigate", "params": {"url": url}}))
                await ws.recv()
        asyncio.run(go())
        time.sleep(wait)


def open_song(y, video_id, wait=None):
    """Navigate the app to a single song (no radio list)."""
    page = next(t for t in httpx.get(CDP + "/json").json()
                if t["type"] == "page" and "music.youtube.com" in t["url"])

    async def go():
        async with websockets.connect(page["webSocketDebuggerUrl"], max_size=None) as ws:
            await ws.send(json.dumps({"id": 1, "method": "Page.navigate",
                                      "params": {"url": f"https://music.youtube.com/watch?v={video_id}"}}))
            await ws.recv()
    asyncio.run(go())
    if wait:
        time.sleep(wait)
    else:
        y.wait_song(video_id, 10); time.sleep(0.8)


def reset_fast(y, video_id):
    """Reset a rating, jumping within the current queue when the song is still there (no page load)."""
    items, cur = y.queue()
    idx = next((i for i, t in enumerate(items) if t["videoId"] == video_id), None)
    if idx is not None:
        y.set_index(idx)
        if y.wait_song(video_id, 5):
            time.sleep(0.35)
            st = y.like_state()
            if st == "INDIFFERENT":
                return st
            (y.like if st == "LIKE" else y.dislike)()
            for _ in range(6):
                time.sleep(0.25)
                if (y.song() or {}).get("videoId") == video_id and y.like_state() == "INDIFFERENT":
                    return "INDIFFERENT"
    return reset_rating(y, video_id)


def reset_rating(y, video_id, tries=3):
    """Set a song's rating back to neutral. Returns the final state."""
    for _ in range(tries):
        open_song(y, video_id)
        s = y.song() or {}
        if s.get("videoId") != video_id:
            continue
        state = y.like_state()
        if state == "INDIFFERENT":
            return state
        (y.like if state == "LIKE" else y.dislike)()
        time.sleep(1.5)
        if (y.song() or {}).get("videoId") == video_id and y.like_state() == "INDIFFERENT":
            return "INDIFFERENT"
        open_song(y, video_id)
        if y.like_state() == "INDIFFERENT":
            return "INDIFFERENT"
    return y.like_state()
