# Instructions for judge agents

You are judging whether songs fit a listener's request, for a research evaluation. Be accurate, strict and consistent.

1. Read the packet file you are given, and the evidence file next to it if you are given one (background
   evidence gathered for every track: web search snippets and top YouTube comments; it can be wrong). The packet has the request, the track that was playing when it was made (the anchor), and several sessions (A, B, C, ...) of tracks that played afterwards.
2. Decide for **every** track in **every** session: does it fit the request, yes or no?
   - Judge the request the way the listener plainly meant it. Example: "more songs by IU" means songs where IU is the main or credited artist. "Same vibe but in English" means English-language vocals with a similar feel to the anchor. "Older songs like this, from before 2015" means released before 2015 and similar to the anchor. "Instrumental versions" means no vocals.
   - A track that is the anchor itself, or a repeat of a track already played in that session, does **not** fit unless the request asks for it.
   - Don't rely on titles alone. The facts given (lyrics language and first lines, upload date, length) come from YouTube Music and are usually right. Upload date is not always the release date.
3. **Research is required** for every track whose verdict isn't settled by the packet facts or by your own specific knowledge of that exact song. This applies especially to:
   - language;
   - release year (the original release, not a re-upload);
   - instrumental vs vocal;
   - which album, drama or film a song comes from;
   - for mood or vibe requests, the song's actual genre, tempo and mood.

   Use web search and fetch pages: Wikipedia, MusicBrainz, Genius, Last.fm tag pages, YouTube pages and comments, lyrics sites. Research several tracks in parallel where you can. A track shown as "?" can be looked up at https://www.youtube.com/watch?v=<videoId>. If the video doesn't exist, the track doesn't fit.
4. Every reason must begin with its basis:
   - `[facts]` if the packet facts settle it;
   - `[evidence]` if the evidence file settles it;
   - `[known]` if you know this exact song;
   - `[researched: <source>]` if you looked it up.

   For mood or vibe requests, don't use `[known]` for songs you can't actually place: research them.
5. Before writing verdicts, write your research notes to the notes path you are given: one line per distinct
   track you looked up, saying what you searched and what you found. Do the research in parallel (several web
   searches per turn). For mood, vibe, tempo, genre and "similar to" requests, every track you can't place from
   specific knowledge of that exact recording needs at least one search.
6. Write your verdicts as JSON to the output path you are given, exactly in this shape:
   `{"combination": N, "verdicts": {"A": [{"i": 1, "fits": true, "reason": "..."}, ...], "B": [...], ...}}`, with every session in the packet
   Give one entry per track, in order. Keep each reason to 20 words or fewer, including its basis tag.
7. Reply with one line: how many tracks fit in each session, and how many tracks you researched.
