
## Per scenario (tracks that fit, of 20)
| # | Request type | Request | Steer (Qwen + harness) | Opus, filter only | YouTube Music controls | Plain radio | Steer handed off at |
|---|---|---|---|---|---|---|---|
| 2 | language | Same vibe as this, but in English. | 18 | 18 | 17 | 15 | 11 |
| 3 | older | Find older songs like 'One More Time' by Sultan  | 1 | 3 | 0 | 1 | 18 |
| 4 | upbeat | Keep this mood, but more upbeat. | 3 | 8 | 7 | 5 | 13 |
| 5 | instrumental | Find instrumental versions of 'Promise' by Choi  | 1 | 0 | 1 | 0 | never |
| 6 | same_source | More from the same album as this. | 7 | 0 | 3 | 0 | never |
| 7 | variety | Play more variety, no artist I've already heard  | 15 | 20 | 18 | 16 | 15 |
| 8 | artist | More songs by Vaundy. | 20 | 3 | 0 | 0 | 11 |
| 9 | artist | More songs by IU. | 20 | 4 | 6 | 3 | 11 |
| 10 | older | Older songs like this one, from before 2015. | 11 | 6 | 10 | 1 | 12 |
| 11 | same_source | More from the same album as this. | 8 | 0 | 1 | 0 | never |
| 12 | instrumental | Instrumental versions of songs like this. | 14 | 2 | 2 | 0 | 11 |
| 13 | same_source | More from the same album as this. | 9 | 0 | 1 | 0 | never |
| 14 | instrumental | Instrumental versions of songs like this. | 13 | 9 | 0 | 0 | 11 |
| r1 | artist | More songs by V. | 19 | 3 | 3 | 2 | 11 |

## Overall fit (14 scenarios, share of 20 tracks, bootstrap 95% CI)
| Arm | Fit | 95% CI |
|---|---|---|
| Steer (Qwen + harness) | 0.57 | 0.39 to 0.73 |
| Opus, filter only | 0.27 | 0.12 to 0.45 |
| YouTube Music controls | 0.25 | 0.11 to 0.41 |
| Plain radio | 0.15 | 0.03 to 0.31 |

## Steer minus each arm, paired by scenario
| Versus | Difference | 95% CI | Better / tied / worse |
|---|---|---|---|
| Opus, filter only | +0.30 | +0.11 to +0.49 | 10 / 1 / 3 |
| YouTube Music controls | +0.32 | +0.13 to +0.51 | 11 / 1 / 2 |
| Plain radio | +0.41 | +0.23 to +0.60 | 11 / 1 / 2 |

## By request type (mean fit; n scenarios)
| Request type | n | Steer (Qwen + harness) | Opus, filter only | YouTube Music controls | Plain radio |
|---|---|---|---|---|---|
| language | 1 | 0.90 | 0.90 | 0.85 | 0.75 |
| older | 2 | 0.30 | 0.22 | 0.25 | 0.05 |
| upbeat | 1 | 0.15 | 0.40 | 0.35 | 0.25 |
| instrumental | 3 | 0.47 | 0.18 | 0.05 | 0.00 |
| same_source | 3 | 0.40 | 0.00 | 0.08 | 0.00 |
| variety | 1 | 0.75 | 1.00 | 0.90 | 0.80 |
| artist | 3 | 0.98 | 0.17 | 0.15 | 0.08 |

## Inside Steer's window vs after hand-off (other arms scored at the same track positions)
| Phase | Scenarios | Tracks | Steer (Qwen + harness) | Opus, filter only | YouTube Music controls | Plain radio |
|---|---|---|---|---|---|---|
| Inside the window | 14 | 198 | 0.64 | 0.29 | 0.24 | 0.14 |
|   Steer minus Opus, filter only | | | +0.35 (+0.17 to +0.51) | | | |
|   Steer minus YouTube Music controls | | | +0.40 (+0.20 to +0.60) | | | |
|   Steer minus Plain radio | | | +0.50 (+0.29 to +0.71) | | | |
| After hand-off | 10 | 82 | 0.56 | 0.38 | 0.35 | 0.24 |
|   Steer minus Opus, filter only | | | +0.18 (-0.18 to +0.53) | | | |
|   Steer minus YouTube Music controls | | | +0.20 (-0.09 to +0.51) | | | |
|   Steer minus Plain radio | | | +0.32 (+0.08 to +0.57) | | | |

## Effort and cost
| Arm | Taps per session | Messages per session | Model cost per listening hour |
|---|---|---|---|
| Steer (Qwen + harness) | 6.5 | 3.4 | $0.037 (Qwen at OpenRouter price) |
| Opus, filter only | 11.6 | 5.9 | $0.51 (API price reported by Claude Code) |
| YouTube Music controls | 29.9 | 0.0 | none |

Steer latency: message median 8.3s; review median 4.5s; hand-off median 17.5s (10 hand-offs). Track changes with no model call (request expired): 91 of 280.
