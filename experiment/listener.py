"""Simulated listener and judge. Model is set by JUDGE_MODEL ('local' = self-hosted Qwen, else an OpenRouter id)."""
import json, os, re
from steer import llm

MODEL = os.environ.get("JUDGE_MODEL", "local")


def _t(t):
    s = f'"{t.get("title")}" by {t.get("artist")}' + (f', album "{t["album"]}"' if t.get("album") else "") + \
        (f", {t['year']}" if t.get("year") else "") + (f", {t['length']}" if t.get("length") else "")
    extra = []
    if t.get("lyrics_language"): extra.append(f"lyrics: {t['lyrics_language']}")
    if t.get("lyrics_start"): extra.append(f"first lines: {t['lyrics_start'][:150]}")
    if t.get("upload_date"): extra.append(f"uploaded {t['upload_date']}")
    return s + (" [" + "; ".join(extra) + "]" if extra else "")


def _json(text):
    """The first JSON object in a model reply (replies sometimes carry two, or trailing text)."""
    text = text or ""
    for i, ch in enumerate(text):
        if ch == "{":
            try:
                obj, _ = json.JSONDecoder().raw_decode(text[i:])
                if isinstance(obj, dict):
                    return obj
            except ValueError:
                continue
    return {}


def _ask(prompt, max_tokens=300):
    r = llm.chat(MODEL, [{"role": "user", "content": prompt}], max_tokens=max_tokens, temperature=0)
    return r.choices[0].message.content or ""


def fill_goal(template, anchor):
    p = (f"You are a music listener. The song playing now is {_t(anchor)}.\n"
         f"Turn this template into one short, natural request you'd type to a music assistant, filling the bracket from "
         f"the current song. For [another language], pick English if the song isn't in English, otherwise Korean.\n"
         f"Template: {template}\nAnswer with JSON: {{\"goal\": \"...\"}}")
    return _json(_ask(p)).get("goal") or template


def judge(goal, anchor, track, earlier_artists):
    p = (f"A listener asked their music app: \"{goal}\"\nThey said this while {_t(anchor)} was playing.\n"
         f"Artists already played this session before this track: {', '.join(earlier_artists) or 'none'}.\n"
         f"Track now playing: {_t(track)}.\n"
         f"Does this track fit what the listener asked for? Use what you know about the song and artist. "
         f"Answer with JSON: {{\"fits\": true or false, \"reason\": \"<10 words\"}}")
    d = _json(_ask(p))
    return bool(d.get("fits")), d.get("reason", "")


def followup(goal, misses):
    p = (f"You asked your music assistant: \"{goal}\". But it just played: "
         + "; ".join(_t(t) for t in misses) + ".\nWrite one short follow-up message, as a normal listener would: "
         "say plainly what was wrong with these songs and restate what you want. Don't ask questions, don't mention "
         "metadata or percentages. Answer with JSON: {\"message\": \"...\"}")
    return _json(_ask(p)).get("message") or f"That's not what I asked for: {goal}"


def switch_query(goal, anchor):
    p = (f"You want: \"{goal}\" (said while {_t(anchor)} was playing). You'll search YouTube Music for one song that fits "
         f"and start a radio from it. Answer with JSON: {{\"query\": \"<search query>\"}}")
    return _json(_ask(p)).get("query") or goal


FRONTIER_PROMPT = ("Here are all of the user's messages to their music app, the songs that have played, and the songs "
                   "in the queue. Filter the queue accordingly.\nAnswer with JSON: {\"remove\": [videoIds to remove]}")


def frontier_filter(model, messages, played, queue):
    """Minimal baseline: no tools, one call, can only remove queued tracks."""
    body = json.dumps({"user_messages": messages, "played": played, "queue": queue}, ensure_ascii=False)
    r = llm.chat(model, [{"role": "user", "content": FRONTIER_PROMPT + "\n\n" + body}], max_tokens=800, temperature=0)
    d = _json(r.choices[0].message.content)
    return [v for v in d.get("remove", []) if isinstance(v, str)], r
