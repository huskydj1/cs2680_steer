"""A copy of the app's queue for evaluation. Supports exactly the operations Steer uses (read, remove, add after
current, move, next). Steer never likes or dislikes, so its behaviour on this copy is the same as on the live app."""
import copy
from .tools import track_facts, SEARCH_META, _yt, _song


class VirtualQueue:
    virtual = True

    def __init__(self, items, cur):
        self.items = [dict(t, selected=False) for t in copy.deepcopy(items)]
        self.cur = cur

    def queue(self):
        return [dict(t, selected=(i == self.cur)) for i, t in enumerate(self.items)], self.cur

    def song(self):
        t = self.items[self.cur]
        return {"videoId": t["videoId"], "title": t["title"], "artist": t["artist"]}

    def remove(self, index):
        if index > self.cur:
            del self.items[index]

    def radio_tracks(self, video_id, limit=30):
        """Stand-in for the app's signed-in radio: the anonymous radio for the song (not personalised)."""
        w = _yt.get_watch_playlist(videoId=video_id, radio=True, limit=limit + 5)
        out = []
        for t in w["tracks"]:
            x = _song(t)
            if x["videoId"] and x["videoId"] != video_id:
                SEARCH_META[x["videoId"]] = x
                out.append({"videoId": x["videoId"], "title": x["title"], "artist": x["artists"], "album": x["album"],
                            "year": x["year"], "length": x["length"]})
        return out[:limit]

    def add(self, video_id, after_current=True, by_steer=True):
        f = track_facts(video_id); m = SEARCH_META.get(video_id, {})
        t = {"videoId": video_id, "title": f.get("title") or m.get("title") or "?", "artist": f.get("artist") or m.get("artists") or "?",
             "album": f.get("album") or m.get("album"),
             "year": f.get("year"), "length": f.get("length"), "selected": False, **({"added_by_steer": True} if by_steer else {"reseeded": True})}
        self.items.insert(self.cur + 1 if after_current else len(self.items), t)

    def move(self, index, to_index):
        t = self.items.pop(index); self.items.insert(max(self.cur + 1, to_index), t)

    def next(self):
        self.cur = min(self.cur + 1, len(self.items) - 1)
