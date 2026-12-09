# Steer: talking back to your music recommendations

Steer adds a chat box to the YouTube Music desktop app. You type what you want to hear ("more songs by IU",
"instrumental versions of songs like this", "older songs like this, from before 2015"), and one agent, running on a
small open model (Qwen3.6-35B-A3B on a single GPU), edits the upcoming queue right away and keeps it on track as songs
play. A request covers only the next 10 songs; after that Steer hands the queue back to YouTube Music's own radio.

- **Demo video:** [Google Drive](https://drive.google.com/file/d/12pxI1WQ49rYBrjhCi4RrlZDxVBBzck6_/view?usp=sharing)
- **Poster:** [`docs/poster.pdf`](docs/poster.pdf) (36 × 24 in)
- **Blog post:** CS 2680 course blog, [blog.cs2680.com](https://blog.cs2680.com/) (2026 projects)

## Main result

14 test sessions, each with one request, scored song by song by blind Claude Sonnet judges (1,120 songs in all).
Fit is the share of songs that match the request; 95% bootstrap confidence intervals over sessions.

| Approach | While Steer could change the queue (198 songs) | After the hand-back (82 songs) | Taps + messages per session | Model cost per listening hour |
|---|---|---|---|---|
| **Steer** (Qwen + this harness) | **0.64** (0.44–0.82) | 0.56 (0.35–0.76) | 6.5 + 3.4 | $0.04 |
| Claude Opus 5.5, may only remove songs | 0.29 (0.15–0.45) | 0.38 (0.14–0.66) | 11.6 + 5.9 | $0.51 |
| YouTube Music like and dislike buttons | 0.24 (0.10–0.41) | 0.35 (0.15–0.57) | 29.9 + 0 | – |
| Default radio, no feedback | 0.14 (0.02–0.29) | 0.24 (0.07–0.45) | – | – |

Paired by session, while Steer could change the queue, Steer beat the buttons by +0.40 (+0.20 to +0.60) and
Opus by +0.35 (+0.17 to +0.51). After the hand-back, its lead over the buttons (+0.20, −0.09 to +0.51) and over Opus
(+0.18, −0.18 to +0.53) is not significant. Steer did worse than every other approach on "same mood, more upbeat" (1 session).
The full tables are in [`results/poster_tables.md`](results/poster_tables.md).

## What is in this repository

| Path | Contents |
|---|---|
| `steer/` | The product: chat panel, agent loop, tools, request expiry, YouTube Music client |
| `experiment/` | Experiment runners, simulated persona, judging packets, analysis, protocol and judge instructions |
| `runs/` | Raw measurements: every session's played tracks, persona actions, agent traces, judge verdicts and notes |
| `data/` | Seed songs, saved radios, the AI-artist list, and caches of track facts and judge evidence |
| `figures/figs.py` | Draws every poster and blog figure |
| `results/poster_tables.md` | Output of the analysis script for the poster run |
| `infra/` | Scripts that serve the model with SGLang on the course Slurm cluster |
| `RESULTS.md` | Results of the earlier design, where a request never expired, and the harness ablation (v3.2 → v3.4) |
| `docs/poster.pdf` | The poster |

### How Steer works (`steer/`)
- `app.py` injects the chat panel into the app page through the Chrome DevTools Protocol, sends messages to the agent,
  and wakes the agent for a queue review whenever the song changes.
- `agent.py` is a single agent loop (no subagents) with two triggers: a typed message, which gets up to 6 model
  calls, and a review on each new song, which gets up to 4. Each turn the model sees the queue with facts per track
  (lyrics language and first lines, year, length, AI-artist flag). Lookups in one step run in parallel; edits run
  after them. A review can answer "ok" and change nothing.
- `horizon.py` makes requests expire: Steer may edit only the next 10 songs after a request. When the window closes,
  Steer restarts YouTube Music's radio from a song it chose and stops editing, with no model call.
- `tools.py` holds the 20 tools: queue edits (remove, add, move), YouTube Music search, related tracks, an artist's
  full song list, an album's tracks, lyrics, web search, top YouTube comments, Wikipedia, MusicBrainz, the AI-artist
  list, and notes the agent keeps for itself.
- `ytm.py` is the client for the desktop app's API Server plugin; `vqueue.py` is a queue copy for offline replay;
  `llm.py` holds the OpenAI-compatible clients (self-hosted model, OpenRouter, or the Claude Code CLI).

## Hardware and software

| | Used for every reported number |
|---|---|
| Model server | 1 × NVIDIA RTX PRO 4500 (Slurm job, 8 CPUs, 28 GB RAM) on the CS 2680 course cluster |
| Model | `nvidia/Qwen3.6-35B-A3B-NVFP4`, served as `cs2680-model` by SGLang 0.5.20, flags in `infra/flags.txt`; thinking off, temperature 0.2 |
| Client | Apple M2 Pro, 16 GB, macOS 15.5; model reached through an SSH tunnel at `127.0.0.1:30100` |
| App | YouTube Music desktop app (th-ch/youtube-music) 3.12.1 with the API Server plugin on, launched with `--remote-debugging-port=9333`, signed in to one personal account |
| Python | 3.11.8; packages pinned in `requirements.txt` |
| Persona (simulated user) | Qwen3.6-35B-A3B on the same server (`experiment/listener.py`, `JUDGE_MODEL=local`) |
| Opus baseline | Claude Opus 5.5 through the Claude Code CLI 2.1.337, with no tools (`claude-cli:opus` in `steer/llm.py`) |
| Judges | Claude Sonnet agents in Claude Code, one per session, following `experiment/JUDGE_INSTRUCTIONS.md` with web research |
| Figures | matplotlib 3.8.4 |

Cost for Steer is Qwen's token count priced at OpenRouter's rate for `qwen/qwen3.6-35b-a3b` ($0.113 per million input
tokens, $0.85 per million output tokens, 2026-12-06), since the course GPU has no bill. Opus cost is the API price that
the Claude Code CLI reports for each call; it ran under a university license, so nothing was actually billed.
"Per listening hour" assumes 3.5-minute songs.

## Install

```bash
git clone https://github.com/huskydj1/cs2680_steer.git && cd cs2680_steer
python3.11 -m venv .venv && .venv/bin/pip install -r requirements.txt
```

Reproducing the tables and figures from the saved data needs only Python (the analysis scripts use the standard
library; the figures need matplotlib). Running Steer or the experiment needs more: see below.

## Reproduce the reported numbers from the saved data

No GPU, app or API key is needed. Each command reads only files in `runs/`.

```bash
# Poster and blog: overall fit, the before/after hand-back split, paired differences, by request type,
# taps and messages, cost and latency
python3 experiment/poster_tables.py runs/poster runs/poster_s1 --drop=1     # = results/poster_tables.md

# Harness ablation (RESULTS.md): Steer v3.2 vs v3.4, earlier protocol with no expiry
python3 experiment/analyze.py runs/final runs/final_steer:steer_v32 runs/final_frontier:frontier runs/final_v34:steer_v34 \
    --sides=steer_v32,frontier,steer_v34 --judge=judge_v34        # held-out: 0.51 -> 0.67, +0.16 (0.06 to 0.28)
python3 experiment/analyze.py runs/dev2 runs/dev2_v32:steer_v32 runs/dev2_v34:steer_v34 \
    --sides=steer_v32,steer_v34 --judge=judge_v34                 # dev: 0.61 -> 0.72, +0.10 (-0.01 to 0.23)

# Figures (PNG next to the script; SVG_DIR=some/dir also writes SVG copies)
python3 figures/figs.py
```

The two `analyze.py` commands rewrite `runs/*/summary_judge_v34.json` with identical content.

### Which data is behind each figure

| Figure | Drawn by | Numbers from |
|---|---|---|
| System overview, agent harness | `figs.py` `system()`, `harness()` | Diagrams of `steer/` (no data) |
| Example trace | `figs.py` `trace()` | Session 12, "Instrumental versions of songs like this": `runs/poster/results.jsonl`, unblinded with `runs/poster/judge/key.json` and `verdict_12.json` |
| Overall fit, before and after hand-back | `figs.py` `overall()` | "Inside Steer's window vs after hand-off" and "Effort and cost" in `results/poster_tables.md` |
| Fit by request type | `figs.py` `by_type()` | "By request type" in `results/poster_tables.md` (all 20 songs per session) |

`overall()` and `by_type()` hold the values copied from `poster_tables.py`'s output, so they don't need to rerun the
bootstrap.

## The poster experiment

The protocol is in [`experiment/PROTOCOL.md`](experiment/PROTOCOL.md) (see "Protocol v3" and the poster run).

- **Workload.** 14 sessions from `experiment/schedule_poster.json`: a seed song's radio, then at the third song a
  request of one of seven types (more by this artist, same album or soundtrack, instrumental versions, older songs
  like this, same vibe in another language, more variety, same mood but more upbeat). The request is filled in from
  the song playing at that moment. Seeds come from `data/seeds.txt`.
- **Approaches.** Steer and the like and dislike buttons run live in the app, one after the other, from a fresh start
  of the same radio. Opus sees the user's messages, the songs played and the queue, and may only remove songs. It runs
  on a copy of the saved radio, which continues with the original seed's radio when filtering empties it
  (`experiment/opus_rerun.py`). The default radio is the saved radio itself.
- **Persona.** Qwen, playing the user, sends the request once, skips songs that don't fit, and follows up after two
  misses in a row. With the buttons it likes, dislikes, and searches for a new song after three misses in a row. A song
  that fits plays 15 seconds; a miss is skipped after 3.
- **Scoring.** The 20 songs after the request are scored. `experiment/judge_packets.py` writes one blind packet per
  session with the approaches shuffled as A–D (`runs/poster/judge/`). The Opus arm is judged in a separate pass
  (`runs/poster/judge_seed/`). Each judge agent reads the packet and the evidence from `experiment/research_tracks.py`,
  researches every unsettled song on the web, and writes `verdict_N.json` and `notes_N.md`. Analysis only unblinds and
  aggregates. On an earlier run, two independent judges agreed on 89% of 300 songs (Cohen's κ = 0.76).

Things a reader should know about this data:
- **Scenario 1 was rerun.** Steer's handling of artist requests was fixed after scenario 1 had run. Scenario 1 was
  rerun with the fix, all four approaches included, as `runs/poster_s1` ("r1" in the tables), and `--drop=1` leaves
  the original out. The original is kept in `runs/poster` and `runs/poster/poster_summary_original_s1.json`.
- **The scenario set was changed during the run**, at my request: scenarios 9 and 14 switched from language and
  variety to artist and instrumental after scenarios 1–3 were judged, and scenario 11 switched from upbeat to same
  album after scenario 4. The note in `schedule_poster.json` records this. The 14 sessions are not a pre-fixed or
  balanced sample.
- **One persona, one account.** All sessions come from one simulated user on one account whose history is mostly
  Korean and Japanese pop, and the judges are Claude models from the same family as the Opus baseline.

### Rerunning the experiment from scratch

This needs the GPU server, the app signed in, and Claude Code for the Opus arm and the judges. Live runs play music
on the account and add to its history; the runner logs every like and dislike and sets them back to neutral.

```bash
.venv/bin/python -W ignore experiment/run_poster.py runs/X                # Steer + buttons live; writes runs/X, runs/X_opus
.venv/bin/python -W ignore experiment/opus_rerun.py runs/X                # Opus arm with the original-radio refill -> runs/X_opus_seed
.venv/bin/python experiment/judge_packets.py runs/X runs/X_opus:frontier
.venv/bin/python experiment/judge_packets.py runs/X runs/X_opus_seed:frontier_seed --sides=frontier_seed --out=judge_seed
.venv/bin/python experiment/research_tracks.py runs/X                    # evidence files for the judges
# give each judge agent experiment/JUDGE_INSTRUCTIONS.md and one packet; it writes judge*/verdict_N.json
python3 experiment/poster_tables.py runs/X
```

Run against the saved data, the two `judge_packets.py` commands reproduce `runs/poster/judge*/` byte for byte.

## Running Steer

1. **Model.** Serve an OpenAI-compatible endpoint for Qwen3.6-35B-A3B at `127.0.0.1:30100/v1` (or set
   `STEER_LOCAL_URL`), and put its API key in `.serve_key`. On the course cluster, `bash infra/serve_up.sh` does this.
   It expects an SSH host alias `cs2680` and `COURSE_A5_DIR` set to the course's serving kit on the cluster.
2. **App.** Install the YouTube Music desktop app, turn on its API Server plugin (host 127.0.0.1), put the plugin's
   token in `.ytm_token`, and start it with `open -a "YouTube Music" --args --remote-debugging-port=9333`.
3. **Steer.** `.venv/bin/python -m steer.app`, then click the **S** button in the app.

`.serve_key`, `.ytm_token` and `.env` are ignored by git; none are in this repository. `.env` is read only for
`OPENROUTER_API_KEY`, which is optional.

## Other runs

`runs/` also keeps the development history so the numbers in `RESULTS.md` can be checked:
- `dev1`, `dev2*`, `final*` and `probe*` are the earlier protocol (`run2.py`, a request never expires; 15 songs
  scored), across Steer versions v2.1–v3.4. `dev2` and `final` hold the judges' packets and verdicts.
- `latency_v34` measures v3.4's response times; `quick/` is the fast development loop (`experiment/quick.py`), scored
  by the persona, not the judges.
- `poster_dry*`, `poster_opus` (the first Opus arm, which refilled from the song playing: a stronger baseline than the
  real app), `poster_s1_opus`, and the `*_cutoff` folders (an abandoned first attempt at the scenario 1 rerun) are not
  used in any reported number.
- `runs/logs/` holds the console output of the poster runs.

Track facts, judge evidence and the persona's quick verdicts are cached in `data/*_cache.json`, so the analysis does
not call YouTube or the web again. `data/ai_artists.csv` is the community list of AI-generated artists from
[CennoxX/spotify-ai-blocker](https://github.com/CennoxX/spotify-ai-blocker).
