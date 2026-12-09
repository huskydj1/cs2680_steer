# Results (2026-12-06)

**Question.** When a listener wants something specific, does telling Steer in chat make the next tracks fit better,
for less effort, than YouTube Music's own controls, or than a frontier model that just filters the queue?

**Setup** (details in `experiment/PROTOCOL.md`). Each combination is a seed song and a request template, with the
request filled in from the track playing at track 3. The 15 tracks after the request are scored.
- Held-out final set: 20 combinations, with seeds disjoint from dev; the schedule was fixed before any dev results.
- Fit is decided only by blind judge agents (Claude Sonnet, one per combination, with the sides shuffled as A–D and
  web research required).
- Steer is v3.2 on the self-hosted Qwen3.6-35B-A3B. The frontier baseline is Claude Opus 5.5 with no tools and a
  one-line prompt, which can only remove tracks.

## Held-out final (20 combinations, `runs/final`)

| Side | Fit (95% CI) | Effort per run | Cost per listening hour |
|---|---|---|---|
| Plain radio (no feedback) | 0.17 (0.07–0.29) | none | none |
| YouTube Music controls (like / dislike / switch) | 0.23 (0.11–0.36) | 21.9 taps | none |
| Frontier, minimal (Opus, filter only) | 0.31 (0.15–0.48) | 7.7 taps + 4.4 messages | $0.29 (API price reported by Claude Code) |
| **Steer** | **0.51 (0.34–0.67)** | 4.7 taps + 2.8 messages | $0.04 (Qwen at OpenRouter price) |

Paired differences (bootstrap 95% CI):
- Steer − YouTube Music: **+0.28** (0.12 to 0.44); Steer better in 14, tied in 1, worse in 5.
- Steer − frontier: **+0.19** (0.01 to 0.38); Steer better in 9, tied in 4, worse in 7.
- Frontier − YouTube Music: +0.08 (−0.02 to 0.21).

**Effort.** Steer needed only the first message in 10 of 20 runs; the frontier baseline in 7 of 20.

**Latency (Steer).**
- First message: median 11.4 s, p90 17.9 s.
- Queue review on track change: median 3.2 s, p90 9.1 s. Reviews ran while other runs shared the GPU, and on dev
  they took 0.6 s.
- Frontier baseline: first message 5.6 s, reviews 3.6 s.

**By request type** (fit; columns: radio, YouTube Music, frontier, Steer; n = 3, or 2 for variety):

| Request | Radio | YouTube Music | Frontier | Steer |
|---|---|---|---|---|
| More by this artist | 0.00 | 0.07 | 0.17 | **1.00** |
| Instrumental versions | 0.00 | 0.09 | 0.00 | **0.69** |
| More variety | 0.60 | 0.63 | **1.00** | 0.87 |
| Older songs like this | 0.04 | 0.11 | **0.44** | 0.32 |
| Same vibe, other language | 0.47 | 0.58 | 0.51 | 0.58 |
| Same mood, more upbeat | 0.24 | 0.22 | **0.29** | 0.13 |
| Same album / OST | 0.00 | 0.04 | 0.00 | 0.07 |

- **Steer wins** when the right songs are not already in the radio and have to be found: an artist's catalogue, or
  instrumental versions. A filter can't add them.
- **Steer loses on "more upbeat".** It removes and adds tracks, but its picks don't match the judge's sense of tempo
  and mood; titles and lyrics don't show tempo. It also trails the frontier filter on "older", which removes well.
- **"Same album" is near zero for everyone.** In two of the three combinations the anchor is a one-track single. In the
  third (Hisaishi, *Howl's Moving Castle*), YouTube Music has only one playable track from the official soundtrack.

## After failure analysis: Steer v3.4 (post-hoc)
I read v3.2's held-out losses, and all of them came from how the agent was set up, not from the model:
- **Drift.** The chat history kept the user's words ("more from the same album as **this**") but not the track they
  were said over, so each queue review reread "this" as whatever was playing. "More upbeat" from a bittersweet ballad
  slid into hype club pop over a few songs.
- **Copying history.** When a turn ended on a tool call, Steer's own turn was logged as "(done)", and Qwen started
  answering follow-ups with "(done)" and no action.

v3.4 stores each request with the track that was playing, keeps only the user's requests in the history (no assistant
turns to copy), and tells the agent on its last step to queue its best checked candidates. It also has prompt
strategies for "older" and "more upbeat". (v3.3, an intermediate version, logged a summary of each turn instead; Qwen
copied that too, and v3.3 was no better than v3.2.)

Every side was judged again by fresh blind judge agents, with v3.2 and v3.4 in the same packets
(`judge_v34/`):

| | Radio | YouTube Music | Frontier | Steer v3.2 | **Steer v3.4** | v3.4 − v3.2 |
|---|---|---|---|---|---|---|
| Dev (20) | 0.24 | 0.28 | | 0.61 | **0.72** | +0.10 (−0.01 to 0.23) |
| Held-out (20, post-hoc) | 0.17 | 0.23 | 0.31 | 0.51 | **0.67** | +0.16 (0.06 to 0.28) |

- **Held-out:** v3.4 is better than YouTube Music in 13 of 20 combinations and worse in 3 (+0.43, 0.26 to 0.61).
  Against the frontier filter it is +0.36 (0.18 to 0.54).
- **By request type (held-out, v3.2 → v3.4):** older 0.30 → 0.78, language 0.51 → 0.87, instrumental 0.69 → 0.87,
  upbeat 0.22 → 0.40, artist 1.00 → 1.00, variety 0.87 → 0.80, same album 0.07 → 0.
- **Caveat:** the held-out set was seen before v3.4 was written, so its v3.4 number is not a clean held-out result.
  The dev gain points the same way, but its interval includes zero.
- **Cost of the gain:** reviews now change the queue more often (in 60% of reviews, against 12%), so they are slower.
  With only 3 sessions on the GPU, the first message took 13–22 s, against a median of 11 s for v3.2. Reviews took a
  median of 6.7 s (p90 12 s), against 0.6–3 s, but they run while a song plays. Cost is $0.06 per listening hour at
  the OpenRouter price, against $0.04.
- **Judging:** the same judges scored v3.2 at 0.51 (held-out) and 0.61 (dev), close to the first rounds (0.51, 0.65).
  This round's judges researched fewer tracks, and leaned more on the packet facts and their own knowledge.

## Dev set (20 combinations, `runs/dev2`)
Radio 0.22, YouTube Music 0.27, Steer v2.1 0.60, Steer v3.1 0.64. Steer v3.2 was judged in a second round against
v3.1: 0.63 vs 0.65, a tie, with fewer follow-ups (0.9 vs 1.4 per run) and messages twice as fast. Held-out fit
(0.51) is lower than dev (0.63): the held-out set has more mood ("upbeat") and single-album requests, where Steer is
weakest.

## Judge reliability
- Steer v3.1's 300 dev tracks were judged twice by independent judge agents: 89% agreement, Cohen's κ = 0.76.
- The live Qwen listener agrees with the judges on 74–81% of tracks.

## Caveats
- The live listener (skips and follow-up wording) is Qwen for every side; only the judges decide fit.
- Steer and the frontier baseline were replayed on the saved radio snapshots after the live run. Steer's web tools
  were blocked during the live run by rate limiting that I caused (see `experiment/PROTOCOL.md`). Both sides only
  edit the queue, so replay matches live behaviour.
- Final combination 13's YouTube Music run crashed (a listener JSON bug, now fixed) and was rerun live on a fresh
  radio.
- The judges are Claude models, and so is the frontier baseline.
- A full live test (YouTube Music side + Steer) takes about 30 minutes; the frontier replay adds about 8.
