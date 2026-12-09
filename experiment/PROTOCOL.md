# Experiment protocol (fixed 2026-12-06, before any runs)

**Question:** when a listener wants something specific, does telling Steer in chat make the next tracks fit better, for less effort, than YouTube Music's own feedback (like, dislike, skip, switching songs)?

**Focus:** immediate feedback: the 15 tracks after the listener states the goal.

## Goals are written on the fly
Seven templates (`templates.json`), each about a different attribute, none pushing an attribute opposite to another:
1. More songs by [this artist].
2. Same vibe as this, but in [another language].
3. Older songs like this one, from before 2015.
4. Keep this mood, but more upbeat.
5. Instrumental versions of songs like this.
6. More from the same [drama / film / album] as this.
7. More variety: no artist I've already heard this session.

At track 3 of a run, the listener fills the run's template from the track playing, e.g. "More IU." That filled-in sentence is the goal for the run. Because the goal comes from the actual session, it is never trivially met.

## Schedule
`schedule.json` comes from `make_schedule.py` (RNG seed 2680), generated once before any runs:
- 20 combinations, each a seed song and a template.
- 20 different seed songs, drawn from `data/seeds.txt`.
- Each template is used 2–3 times.
- Each combination is run on both sides, in random order. Each side goes first in exactly 10.
- Total: 40 runs, plus 20 plain radios from the same seeds with no feedback.

## One run
1. Reset: clear the queue. Set every like or dislike from the previous run back to neutral.
2. Start radio from the seed song in the desktop app.
3. At track 3, fill in the template to get the goal.
4. The listener reacts to each of the next 15 tracks by a fixed rule. The judge model decides whether each track fits the goal.
5. A track is skipped after a few seconds in both sides. When Steer is running, the next track only starts once Steer has finished acting; that delay is measured separately as latency.

### Listener rule: YouTube Music side
- Track fits: like (1 tap).
- Track doesn't fit: dislike (1 tap). In YouTube Music a dislike also skips the track.
- After 3 misses in a row: search for a song that fits and play it, which also starts a new radio (3 taps: search, type, play). The listener model writes the search query.

### Listener rule: Steer side
- At track 3: send the goal as one chat message.
- Track doesn't fit: skip (1 tap). Steer can see skips.
- After 2 misses in a row: send a follow-up chat message saying what was wrong (1 message).
- During runs, Steer only edits the queue (remove, add, reorder). It never likes or dislikes, so it doesn't change the account.

### Third side: minimal frontier model (added 2026-12-06)
- Same listener rule as the Steer side (goal message, skips, follow-ups after 2 misses in a row).
- At each step, one call to a frontier model with a minimal prompt: "Here are all of the user's messages to their music app, the songs that have played, and the songs in the queue. Filter the queue accordingly." It answers with videoIds to remove.
- No tools, no memory, no search, no adding. Everything beyond filtering is part of Steer.
- Model: Claude Opus 5.5. The OpenRouter key expired, so it is called through the local Claude Code CLI with all tools
  turned off, no MCP servers, no settings and our one-line prompt as the only input (`steer/llm.py: claude_cli`).
- It only edits the queue, so it runs on the same snapshot as Steer (replay), after the live run.

## Listener and judge (updated 2026-12-06)
- The live listener (which tracks to skip, follow-up wording) is the self-hosted Qwen, the same for every side.
- Reported fit comes only from blind judge agents (Claude Sonnet, one per combination). Each sees the goal, the
  anchor and every side's 15 tracks, labelled A/B/C/... in random order (`judge_packets.py`), and decides every track.
- Before judging, `research_tracks.py` gathers background evidence for every distinct track (web search snippets
  and top YouTube comments) into `evidence_N.md`. It collects; it decides nothing. Judges must also research
  further whenever the evidence doesn't settle a track (`JUDGE_INSTRUCTIONS.md`).
- `analyze.py` only aggregates the judges' verdicts.

## Measures (per run)
- **Fit:** share of the 15 scored tracks that fit the goal.
- **Effort:** taps and messages.
- **Follow-ups needed:** how many follow-up messages Steer needed. The aim is to tune Steer so the first message is enough.
- **No-feedback reference:** fit of the plain radio from the same seed, using the goal filled in at its track 3.
- **Steer latency and cost:** seconds and tokens per Steer action.

## Judge
One judge model decides fit from the goal and the track's title, artist, album, year and length, plus looked-up tags. It is the same for both sides. Before results are reported, it is checked against about 100 hand labels.

## Protocol v3: requests expire (added 2026-12-06, `run3.py`)
The earlier runs measured a Steer that kept a request in force for the whole session and, by v3.4, replaced the
whole radio (100% of played tracks were Steer's on dev). The product is now built to steer, not to drive
(`steer/horizon.py`):
- A request opens a window: Steer may edit only the next 10 upcoming tracks. The window shrinks by one with each
  track played through. A skip keeps it open one track longer; a follow-up message opens it fully again. The queue
  tools refuse edits outside the window.
- When the window closes, Steer hands off: everything after the current track is replaced by the signed-in radio of
  the last track the listener played through under the request, and Steer stops editing. If Steer changed nothing
  under the request, the radio is left as it is.
- Standing rules ("no live versions") do not expire, but only remove tracks.

What changes in the evaluation:
- **Steer runs live in the app's real queue.** The hand-off only exists if YouTube Music answers with a radio, so
  a saved copy of a radio cannot test it. `--replay` remains as a development loop; its hand-off radio is the
  anonymous one, not the account's.
- **30 tracks are scored** after the request, on every side. Each side starts from a fresh start of the same
  seed's radio, one after the other, in the schedule's side order.
- **Fit is reported in two parts**, from the same blind judges: while Steer's window is open, and after hand-off
  (tracks YouTube picked on its own). Plain radio and the YouTube Music side are scored at the same track positions.
- **Where each played track came from** is recorded: the original radio, Steer, or the re-seeded radio.
- **Null-request runs** (`--null N`): the listener says "This is great, keep going." Steer should make no edits.
- Earlier results (RESULTS.md, `runs/final`) measured the always-in-force design and are not comparable.

## Account hygiene
- **2026-12-06, 15:15: YouTube History was turned back on** (watched videos and searches) for the test
  account, on purpose, so the radio reflects the account's real listening. From here on, tracks played by runs go
  into the account's history, and run order can affect later radios.
- Runs use one personal YouTube Music account. YouTube watch history was paused on 2026-12-06 before any runs.
- Every like and dislike from a run is logged and set back to neutral before the next run.
- Turn watch history back on when the experiment is finished.
