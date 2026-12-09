"""Steer: one agent, one loop, many tools. Two triggers: a chat message, and a queue review."""
import json, re, time
from concurrent.futures import ThreadPoolExecutor
from . import llm
from .tools import Tools, SCHEMAS, facts_for, save_cache
from .horizon import Horizon

SYSTEM_DRIVE = """You are Steer, an assistant built into the user's YouTube Music app. The user listens normally; \
you shape what plays next so it matches what they want.

You see the user's chat messages and you are also woken up to review the queue as tracks change.
- Every request is about the track that was playing when the user sent it, shown as [said while playing: ...]. \
"this", "this song", "the same album", "this mood" always mean THAT track, never whatever is playing now. Judge \
every candidate against the request and that original track, not against the current track: the queue must not \
drift (e.g. "more upbeat" from a bittersweet ballad must not slide into hype club pop over a few songs).
- When the user tells you what they want: work out what they mean, then fix the upcoming queue right away. \
Remove every upcoming track (in the next 15) that doesn't fit, and add 12-15 fitting tracks you have checked, so the \
whole next half hour fits. Save a short note only if it should be remembered beyond this session.
- When reviewing the queue: apply everything the user has asked for so far (chat history and notes). Check the \
next 5 upcoming tracks strictly; remove any that conflict, including on mood (a slow ballad when they asked for \
upbeat, dark dream-pop when they asked for sunny retro pop). Top up with checked tracks when fewer than 5 fitting \
ones are left. If the next 5 all fit, reply "ok" and call no tools.
- Each message comes with facts about the now-playing and upcoming tracks (lyrics language and first lines, \
year, length, AI-list flag). Trust them over guesses from titles: e.g. an English title can still be a Korean song.
- Only add videoIds that a tool returned. Search, related and album results come with facts; check each candidate \
against the request (language, year, vocals, artist, album/drama, mood) before adding it.
- Strategies:
  * "more by this artist" -> get_artist with the current track's videoId (exact artist, up to 50 songs); queue \
12+ of them, not only the hits.
  * "same album" -> get_album_tracks with the current track's videoId. If it is a single or has only 1-3 playable \
tracks on YouTube Music, say so, queue all of them, then the closest same-source tracks (same film / work / \
composer's versions of it) and the artist's songs from the same period. Never queue another artist's album. "same drama / film / OST" -> find the drama name, then get_album_tracks \
"<drama name> OST".
  * "same vibe but X" -> get_related on the current track and keep candidates that satisfy X; search for more.
  * "older songs" -> same genre, language and feel as the original track, but released earlier (before the year \
asked, if given): check the year / album year of each candidate; search "<artist of the original> <year range>" \
and the original artist's early albums (get_artist). Remove tracks whose year is unknown or too recent.
  * "more upbeat, same mood" -> keep the original track's genre, language, scene and emotional colour (wistful, \
bittersweet, warm...) and pick its brighter, faster mid-tempo relatives: the original artist's and related \
artists' livelier songs (get_artist, get_related on the ORIGINAL videoId). Not a different genre, not hype \
dance/club pop unless the original was dance pop, and not slow ballads.
  * "instrumental versions" -> real instrumental versions of the current song and of similar songs: official \
"(Inst.)" / "Instrumental" tracks (often on the same album or OST: get_album_tracks), and piano, guitar or string \
covers of those songs by named cover artists (search "<song title> piano", "<song> inst"). Not generic piano or \
ambient pieces with mood titles ("Quiet Night Piano for Studying") from unknown artists: those are AI filler.
  * "variety" -> avoid any artist already in the session history.
  * mood / vibe / genre ("keep this mood", "same vibe", "more upbeat") -> on the first message, in the same step \
as get_related, call web_search ("<title> <artist> song genre mood") and get_comments on the current track to learn \
its genre, tempo and feeling. Pick candidates that match it. In reviews, use web_search only when a decision hinges \
on an unfamiliar track.
- Don't re-add songs already played.
- Be fast: the user is waiting. Put all independent lookups in ONE step (several tool calls at once); aim for \
at most 3 steps per message.
- If a request can't be fully met, queue the closest fitting songs and say so in one sentence.
- Search results are full of AI-generated filler and generic "playlist" artists. Prefer established, real artists; \
check unfamiliar artist names with check_ai_artist before adding (add_to_queue also refuses listed ones).
- Never like or dislike songs. Only edit the queue.
- Keep chat replies to one short sentence. Act first, then reply."""


# The product prompt: a request opens a window that expires (steer/horizon.py). SYSTEM_DRIVE is the earlier
# always-in-force prompt, kept so the earlier evaluation (experiment/run2.py) can be reproduced.
_A = """- When the user tells you what they want: work out what they mean, then fix the upcoming queue right away. \
Remove every upcoming track (in the next 15) that doesn't fit, and add 12-15 fitting tracks you have checked, so the \
whole next half hour fits. Save a short note only if it should be remembered beyond this session.
"""
_B = """- When reviewing the queue: apply everything the user has asked for so far (chat history and notes). Check the \
next 5 upcoming tracks strictly; remove any that conflict, including on mood (a slow ballad when they asked for \
upbeat, dark dream-pop when they asked for sunny retro pop). Top up with checked tracks when fewer than 5 fitting \
ones are left. If the next 5 all fit, reply "ok" and call no tools.
"""
_A2 = """- You steer; you do not take over. The queue is YouTube Music's radio, picked for this listener by YouTube's \
recommender, and it stays that way. A request gives you a window: only the next few upcoming tracks (each message \
says how many, and shows exactly those). The tools refuse edits outside it. The window shrinks as tracks play, and \
when it closes the queue goes back to YouTube's radio, restarted from a track you steered to. So your job is to \
turn the listening in the right direction, not to program the whole session.
- When the user tells you what they want: work out what they mean, then fix your window right away. Keep the \
radio's tracks that fit. Remove the ones that don't. Fill the gaps with tracks you have checked, so every track in \
the window fits. Take candidates from get_related first (YouTube's own radio for a song: the original track, or a \
track in the window that fits); use search_songs, get_artist and get_album_tracks when the request needs songs a \
radio would not contain (an artist's catalogue, an album or OST, instrumental versions, another language or era). \
add_to_queue takes only as many tracks as the window has room for: put the best first.
- If a message asks for no change (praise, thanks, "keep going", "this is great"), the radio is already right: \
call no tools, in this message and in the reviews after it, and reply in one short sentence.
- Only when the user's own words forbid something for good ("no live versions", "no explicit lyrics"), call \
set_rule with their words. Never invent a rule, and never make one out of a request for more of something. Rules \
don't fade. Save a note only for something to remember beyond this session.
"""
_B2 = """- When reviewing the queue: apply the user's requests to the tracks shown (your window). Remove any that conflict, \
including on mood (a slow ballad when they asked for upbeat, dark dream-pop when they asked for sunny retro pop), and \
replace them with checked tracks. If they all fit, reply "ok" and call no tools. When the review says the request \
has expired, the tracks shown are YouTube's: remove only tracks that break a standing rule, and add nothing.
"""
assert _A in SYSTEM_DRIVE and _B in SYSTEM_DRIVE
SYSTEM = SYSTEM_DRIVE.replace(_A, _A2).replace(_B, _B2).replace("queue 12+ of them", "queue them")

_POOL = ThreadPoolExecutor(16)


class Steer:
    def __init__(self, ytm, session, notes_path, model="local", max_steps=6, horizon=None):
        """horizon: a Horizon makes requests expire (the product). None = a request stays in force for the whole
        session and Steer may rewrite the whole queue (the behaviour the earlier evaluation measured)."""
        self.tools = Tools(ytm, session, notes_path)
        self.horizon = self.tools.horizon = horizon
        self.reseeded = set()       # videoIds that came from a hand-off radio
        self.session, self.model, self.max_steps = session, model, max_steps
        self.chat_log = []          # [{"role": "user"/"assistant", "content": ...}] across the session
        self.trace = []             # per-turn record for evaluation

    def _context(self):
        notes = self.tools.read_notes()["notes"]
        h = self.horizon
        ctx = (SYSTEM if h is not None else SYSTEM_DRIVE) + "\n\nSaved notes about the user:\n" + ("\n".join(f"[{n['id']}] {n['text']}" for n in notes) or "(none)")
        reqs = [m["content"] for m in self.chat_log[-8:]]
        if reqs:
            ctx += "\n\nThe user's requests so far, oldest first (each about the track playing when it was said):\n" + "\n".join(f"- {r}" for r in reqs)
        if h is not None and h.rules:
            ctx += "\n\nStanding rules (never expire):\n" + "\n".join(f"- {r}" for r in h.rules)
        return [{"role": "system", "content": ctx}]

    def _run(self, kind, user_content):
        t0 = time.time()
        msgs = self._context() + [{"role": "user", "content": user_content}]
        n_calls0, usage, reply, steps = len(self.tools.calls), {"prompt": 0, "completion": 0}, "", 0
        limit = self.max_steps if kind == "message" else 4
        for steps in range(1, limit + 1):
            if steps == limit - 1:
                msgs.append({"role": "user", "content": "[One step left: add your best checked candidates to the queue now "
                             "(add_to_queue), then reply in one sentence.]"})
            r = llm.chat(self.model, msgs, tools=SCHEMAS, max_tokens=1200)
            usage["prompt"] += r.usage.prompt_tokens; usage["completion"] += r.usage.completion_tokens
            m = r.choices[0].message
            if not m.tool_calls:
                reply = m.content or ""
                break
            msgs.append({"role": "assistant", "content": m.content or "",
                         "tool_calls": [tc.model_dump() for tc in m.tool_calls]})
            def run(tc):
                try:
                    args = json.loads(tc.function.arguments or "{}")
                except json.JSONDecodeError:
                    args = {}
                return self.tools.call(tc.function.name, args)
            # lookups in one step run in parallel; queue edits run after them, in order
            edits = ("remove_from_queue", "add_to_queue", "move_in_queue")
            look = [tc for tc in m.tool_calls if tc.function.name not in edits]
            outs = dict(zip([tc.id for tc in look], _POOL.map(run, look)))
            for tc in m.tool_calls:
                if tc.id not in outs:
                    outs[tc.id] = run(tc)
            for tc in m.tool_calls:
                msgs.append({"role": "tool", "tool_call_id": tc.id, "content": json.dumps(outs[tc.id], ensure_ascii=False)[:6000]})
        rec = {"kind": kind, "input": user_content[:500], "reply": reply, "steps": steps,
               "tool_calls": self.tools.calls[n_calls0:], "tokens": usage, "seconds": round(time.time() - t0, 2)}
        self.trace.append(rec)
        return rec

    def _queue_with_facts(self, n):
        q = self.tools.get_queue(n)
        tracks = ([q["now_playing"]] if q["now_playing"] else []) + q["upcoming"]
        facts = {f["videoId"]: f for f in facts_for(tracks)}
        keep = ("album", "year", "upload_date", "length", "lyrics_language", "lyrics_start", "ai_listed_artist")
        def merge(t):
            f = facts.get(t["videoId"], {})
            m = {**{k: v for k, v in t.items() if v not in (None, "")}, **{k: f.get(k) for k in keep if f.get(k) not in (None, "", False)}}
            if m.get("lyrics_start"):
                m["lyrics_start"] = m["lyrics_start"][:80]
            return m
        if q["now_playing"]:
            q["now_playing"] = merge(q["now_playing"])
        q["upcoming"] = [merge(t) for t in q["upcoming"]]
        save_cache()
        return q

    @staticmethod
    def _summary(rec):
        n = {"remove_from_queue": 0, "add_to_queue": 0}
        for c in rec["tool_calls"]:
            if c["tool"] in n:
                n[c["tool"]] += len((c.get("args") or {}).get("videoIds") or [])
        acts = f"[removed {n['remove_from_queue']} and added {n['add_to_queue']} tracks]"
        return (rec["reply"].strip() + " " + acts) if rec["reply"].strip() else acts

    def _window_note(self):
        h = self.horizon
        if h is None:
            return ""
        if h.open:
            return (f" [Your window: the next {h.left} upcoming tracks, shown below. Everything after them is "
                    f"YouTube's radio and not yours to edit.]")
        return " [The request has expired. Only remove tracks that break a standing rule; add nothing.]"

    def on_track_change(self, track, skipped=False):
        """Call when a track has finished or been skipped (track = that track). Shrinks the window; when it
        closes, hands the queue back to YouTube's radio. Returns the hand-off record, or None."""
        h = self.horizon
        if h is None or not h.on_track(track, skipped):
            return None
        return self.handoff(track)

    @staticmethod
    def _credited(t):
        return {x.strip().lower().replace("′", "'").replace("’", "'") for x in
                re.split(r",|&| x | feat\.? ", t.get("artist") or "") if x.strip()}

    def _artist_songs(self):
        """If the tracks the listener kept under this request are (all but one) by a single artist, and not all from
        one album, the request was for that artist: return (their songs from YouTube Music, artist name). Else ([], None)."""
        h = self.horizon
        names = [n for t in h.kept for n in self._credited(t)]
        top = max(set(names), key=names.count) if names else None
        hits = [t for t in h.kept if top in self._credited(t)]
        albums = {t.get("album") for t in h.kept}
        if not top or len(h.kept) < 5 or len(hits) < len(h.kept) - 1 or (len(albums) == 1 and None not in albums):
            return [], None
        if getattr(self, "_cat", (None,))[0] != top:
            one = next((t for t in reversed(hits) if (t.get("artist") or "").lower().startswith(top[:4])), hits[-1])
            got = self.tools.get_artist(videoId=one["videoId"])
            self._cat = (top, [{"videoId": x["videoId"], "title": x.get("title"), "artist": x.get("artists") or one["artist"]}
                               for x in got.get("songs", [])], got.get("name") or top)
        return self._cat[1], self._cat[2]

    def _artist_fill(self):
        """Keep an artist request's window on that artist: swap tracks by anyone else for songs from the artist's list.
        Done in code, before the model's review, because the model lets a stray radio track through at the window's edge."""
        h, y = self.horizon, self.tools.y
        if h is None or not h.open:
            return
        try:
            songs, who = self._artist_songs()
            if not who:
                return
            top = self._cat[0]
            items, cur = y.queue(); cur = cur or 0
            stray = [t["videoId"] for t in items[cur + 1: cur + 1 + h.left] if top not in self._credited(t)]
            if not stray:
                return
            heard = {(t["title"] or "").strip().lower() for t in items[: cur + 1 + h.left]}
            fresh = [x["videoId"] for x in songs if (x["title"] or "").strip().lower() not in heard]
            if fresh:
                self.tools.call("remove_from_queue", {"videoIds": stray})
                self.tools.call("add_to_queue", {"videoIds": fresh[: len(stray)]})
        except Exception:
            pass

    def handoff(self, now=None, size=25):
        """Replace everything after the current track with the signed-in radio of the last track the listener
        played through under the request. From here YouTube's recommender picks, starting where Steer steered."""
        t0, h, y = time.time(), self.horizon, self.tools.y
        live = not getattr(y, "virtual", False)
        seed = h.seed(now) or {}
        rec = {"kind": "handoff", "seed": {k: seed.get(k) for k in ("videoId", "title", "artist")}, "added": 0,
               "removed": 0, "reply": "", "steps": 0, "tool_calls": [], "tokens": {"prompt": 0, "completion": 0}}
        if h.edits == 0:                 # Steer changed nothing under this request: the radio is already right
            rec.update(note="no edits under this request; radio left as it is", seconds=0.0)
            h.handoffs += 1; self.trace.append(rec)
            return rec
        try:
            # A request for one artist: a radio would drift to other artists, so continue with YouTube Music's own
            # list of the artist's songs, and only then the radio.
            catalogue, who = self._artist_songs()
            if who:
                rec["mode"] = f"artist: {who}"
            radio = y.radio_tracks(seed["videoId"], size + 20) if seed.get("videoId") else []
            radio = catalogue + [t for t in radio if t["videoId"] not in {c["videoId"] for c in catalogue}]
            items, cur = y.queue()
            cur = cur or 0
            heard = {t["videoId"] for t in items[:cur + 1]}
            heard_names = {(t["title"] or "").lower() + "|" + (t["artist"] or "").lower() for t in items[:cur + 1]}
            new = [t for t in radio if t["videoId"] not in heard
                   and (t["title"] or "").lower() + "|" + (t["artist"] or "").lower() not in heard_names][:size]
            if len(new) >= 5:                               # too few: leave the queue as it is
                old_end = len(items)
                for t in new:                               # the new radio goes to the end, in order...
                    y.add(t["videoId"], after_current=False, by_steer=False); self.reseeded.add(t["videoId"])
                    if live: time.sleep(0.25)
                for idx in range(old_end - 1, cur, -1):     # ...then the old tail goes, last track first
                    _, c2 = y.queue()
                    if idx > (c2 or 0):
                        y.remove(idx); rec["removed"] += 1
                        if live: time.sleep(0.2)
                rec["added"] = len(new)
                self.tools.added -= self.reseeded           # a track YouTube's radio brought back is YouTube's pick
        except Exception as e:
            rec["error"] = f"{type(e).__name__}: {e}"
        h.handoffs += 1
        rec["seconds"] = round(time.time() - t0, 2)
        self.trace.append(rec)
        return rec

    def _refill(self, rec=None, floor=8, size=20):
        """Never leave the listener with an (almost) empty queue: if removals have left fewer than `floor` upcoming
        tracks, add the signed-in radio of the last track they played through (or the current one) at the end."""
        h, y = self.horizon, self.tools.y
        if h is None:
            return rec
        try:
            items, cur = y.queue(); cur = cur or 0
            if len(items) - 1 - cur >= floor:
                return rec
            seed = h.seed(items[cur] if items else None) or {}
            have = {t["videoId"] for t in items}
            names = {(t["title"] or "").lower() + "|" + (t["artist"] or "").lower() for t in items}
            new = [t for t in (y.radio_tracks(seed["videoId"], size + 30) if seed.get("videoId") else [])
                   if t["videoId"] not in have and (t["title"] or "").lower() + "|" + (t["artist"] or "").lower() not in names][:size]
            for t in new:
                y.add(t["videoId"], after_current=False, by_steer=False); self.reseeded.add(t["videoId"])
                if not getattr(y, "virtual", False): time.sleep(0.25)
            self.tools.added -= self.reseeded
            if rec is not None and new:
                rec["refilled"] = len(new)
        except Exception as e:
            if rec is not None: rec["refill_error"] = f"{type(e).__name__}: {e}"
        return rec

    def on_message(self, text):
        if self.horizon is not None:
            self.horizon.on_request()
        q = self._queue_with_facts(8 if self.horizon is None else self.horizon.size)
        np_ = q.get("now_playing") or {}
        tag = (f"[said while playing: '{np_.get('title')}' by {np_.get('artist')}, videoId {np_.get('videoId')}"
               + (f", album '{np_.get('album')}'" if np_.get("album") else "") + (f", {np_.get('year')}" if np_.get("year") else "") + "]") if np_ else ""
        rec = self._run("message", text + " " + tag + self._window_note() + "\n\n[Current queue, with facts]\n" + json.dumps(q, ensure_ascii=False))
        # only the user's requests go into history (each with its track): assistant turns get imitated instead of acting
        self.chat_log.append({"role": "user", "content": text + " " + tag})
        return self._refill(rec)

    def on_queue_review(self):
        h = self.horizon
        if h is not None and h.reach() == 0:        # request expired and no standing rules: hands off, no model call
            return self._refill({"kind": "idle", "reply": "", "steps": 0, "tool_calls": [], "tokens": {"prompt": 0, "completion": 0}, "seconds": 0.0})
        self._artist_fill()
        q = self._queue_with_facts(6)
        return self._refill(self._run("review", "[Queue review] The track changed. Apply the user's requests above." + self._window_note() + " Current queue:\n"
                         + json.dumps(q, ensure_ascii=False)))
