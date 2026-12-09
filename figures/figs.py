"""Figures for the Steer poster (landscape 36x24 in, built at half scale: 18x12 in, printed at 200%).
Every figure is drawn at the width it is placed at (W in), so a 9 pt label here prints at 18 pt.
usage: python3 figures/figs.py   (writes PNGs next to this file; SVG_DIR=dir also writes SVGs)"""
import json, os, pathlib
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch, Circle, Rectangle

HERE = pathlib.Path(__file__).parent
RUN = HERE.parent / "runs/poster"
plt.rcParams.update({"font.family": "Arial", "font.size": 9})

W = 5.4                                   # placed width, inches (one poster column)
INK, INK2, LINE, CARD, SHADE = "#1f2933", "#52606d", "#cbd2d9", "#ffffff", "#f3f5f8"
STEER, STEER_PALE, STEER_MID = "#257de0", "#e8f1fc", "#9cc3f2"
OPUS, YTM, RADIO = "#f47230", "#00b894", "#f2a600"
DPI = 300


# ---------- drawing helpers ----------
def canvas(h, xmax=100):
    """A blank figure W wide and h tall, with data units: x 0..xmax, y in the same units (aspect 1)."""
    fig = plt.figure(figsize=(W, h))
    ax = fig.add_axes([0, 0, 1, 1]); ax.axis("off")
    ax.set_xlim(0, xmax); ax.set_ylim(0, xmax * h / W)
    return fig, ax


def card(ax, x, y, w, h, fc=CARD, ec=LINE, lw=1.0, r=1.6, shadow=True, z=1):
    if shadow:
        ax.add_patch(FancyBboxPatch((x + 0.5, y - 0.6), w, h, boxstyle=f"round,pad=0,rounding_size={r}",
                                    fc="#000000", ec="none", alpha=0.07, zorder=z))
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle=f"round,pad=0,rounding_size={r}", fc=fc, ec=ec, lw=lw, zorder=z + 0.1))


def text(ax, x, y, s, size=9, color=INK, weight="normal", ha="center", va="center", style="normal", z=5, ls=1.25):
    ax.text(x, y, s, fontsize=size, color=color, fontweight=weight, ha=ha, va=va, style=style, zorder=z, linespacing=ls)


def arrow(ax, p, q, color=INK2, lw=1.4, both=False, rad=0.0, z=4, ms=11):
    ax.add_patch(FancyArrowPatch(p, q, arrowstyle="<|-|>" if both else "-|>", mutation_scale=ms, lw=lw, color=color,
                                 connectionstyle=f"arc3,rad={rad}", shrinkA=1, shrinkB=1, zorder=z))


def badge(ax, x, y, n, r=2.0, color=STEER):
    ax.add_patch(Circle((x, y), r, fc=color, ec="none", zorder=6))
    text(ax, x, y - 0.1, str(n), size=8, color="white", weight="bold", z=7)


def save(fig, name):
    fig.savefig(HERE / name, dpi=DPI)
    if os.environ.get("SVG_DIR"):   # blog copies: vector, text kept as text
        with plt.rc_context({"svg.fonttype": "none"}):
            fig.savefig(pathlib.Path(os.environ["SVG_DIR"]) / name.replace(".png", ".svg"))
    plt.close(fig)


# ---------- 1. system overview ----------
def system():
    fig, ax = canvas(2.55)                     # y: 0..47
    # app
    card(ax, 1, 14, 30, 31)
    text(ax, 16, 41.2, "YouTube Music\ndesktop app", size=9.5, weight="bold")
    card(ax, 4, 26, 24, 8.5, fc=STEER_PALE, ec=STEER, shadow=False, z=2)
    text(ax, 16, 30.2, "Chat box", size=9, weight="bold", color=STEER)
    card(ax, 4, 16.5, 24, 8.5, fc=SHADE, shadow=False, z=2)
    text(ax, 16, 20.7, "Up-next queue", size=8.5)
    # agent
    card(ax, 38, 14, 25, 31, fc=STEER, ec=STEER)
    text(ax, 50.5, 36.5, "Steer", size=12, weight="bold", color="white")
    text(ax, 50.5, 26, "AI agent\non your laptop", size=8.5, color="white")
    text(ax, 50.5, 18.5, "runs on each message\nand each new song", size=7.8, color="#dbe9fb", style="italic")
    # model
    card(ax, 70, 14, 29, 31)
    text(ax, 84.5, 40.5, "Course GPU", size=9.5, weight="bold")
    text(ax, 84.5, 30.5, "Qwen3.6-35B-A3B\n(small open model)", size=8.5)
    text(ax, 84.5, 20.5, "4-bit, SGLang,\n1× RTX PRO 4500", size=8, color=INK2)
    # links
    arrow(ax, (31.2, 30.2), (37.8, 30.2), both=True)
    arrow(ax, (31.2, 20.7), (37.8, 20.7), both=True)
    arrow(ax, (63.2, 29.5), (69.8, 29.5), both=True)
    text(ax, 66.5, 25.5, "SSH\ntunnel", size=7, color=INK2, style="italic")
    # tools
    card(ax, 1, 0.5, 98, 9, fc=SHADE, shadow=False)
    text(ax, 50, 5.0, "20 tools: change the queue · search YouTube Music · list an artist's or album's songs\n"
                       "lyrics · web search · YouTube comments · Wikipedia · MusicBrainz · AI-artist list", size=7.8, color=INK)
    arrow(ax, (50.5, 13.6), (50.5, 9.8), both=True, ms=8)
    save(fig, "system.png")


# ---------- 2. agent harness: reply, review and hand-off around one tool loop ----------
def harness():
    fig, ax = canvas(3.36)                     # y: 0..63.9
    def lane(y, label):
        text(ax, 1, y, label, size=7.6, color=INK2, weight="bold", ha="left")
    def trigger(y, title, sub):
        card(ax, 1, y, 22, 11, r=1.2)
        text(ax, 12, y + 7.0, title, size=8.2, weight="bold")
        text(ax, 12, y + 2.7, sub, size=7.0, color=INK2)
    lane(57.2, "REPLY")
    trigger(43.5, "You type\na request", "up to 6 steps")
    lane(39.6, "REVIEW")
    trigger(26, "A new song\nstarts", "up to 4 steps")
    # 1. prompt
    card(ax, 27, 26, 28, 28.5)
    badge(ax, 30.3, 50.8, 1)
    text(ax, 33.2, 50.8, "Build the prompt", size=8.6, weight="bold", ha="left")
    text(ax, 29, 38.6, "• rules for each kind of\n   request\n• your requests, each saved\n   with the song playing then\n"
                      "• the next songs, with facts\n   titles hide: lyrics language,\n   year, length, AI-artist flag",
         size=7.0, ha="left", va="center", ls=1.18)
    arrow(ax, (23.2, 49), (26.8, 49), lw=1.2)
    arrow(ax, (23.2, 31.5), (26.8, 31.5), lw=1.2)
    arrow(ax, (55.2, 40), (59, 40), lw=1.2)
    # 2. model + tools loop
    card(ax, 59, 26, 40, 28.5, fc=STEER_PALE, ec=STEER)
    badge(ax, 62.3, 50.8, 2)
    text(ax, 65.2, 50.8, "Qwen picks the next step", size=8.6, weight="bold", ha="left", color=STEER)
    card(ax, 61, 38.6, 36, 8.6, fc=CARD, r=1.0, shadow=False, z=3)
    text(ax, 79, 42.9, "look up songs (several at once): search,\nrelated songs, artist, album, lyrics, web", size=6.9, z=6)
    card(ax, 61, 28.2, 36, 8.6, fc=STEER, ec=STEER, r=1.0, shadow=False, z=3)
    text(ax, 79, 32.5, "change the queue: remove, add, move\n(review: “ok” and no change if all fit)", size=6.9, color="white", z=6)
    arrow(ax, (86, 54.8), (44, 54.8), rad=0.1, lw=1.2)
    text(ax, 65, 60.6, "tool results are added; Qwen picks again until it stops or runs out of steps", size=6.9, color=INK2)
    # hand-off lane
    lane(21.8, "HAND-OFF")
    trigger(5, "10 songs\nhave played", "hand back to YouTube")
    text(ax, 27, 20.2, "Requests expire: Steer may change only the next 10 songs after a request.",
         size=7.1, ha="left")
    sw, g0 = 3.2, 0.55
    for i in range(10):
        ax.add_patch(FancyBboxPatch((27 + i * (sw + g0), 9.8), sw, 6.2, boxstyle="round,pad=0,rounding_size=0.6",
                                    fc="#dde2e7" if i < 3 else STEER, ec="none", zorder=3))
    text(ax, 27 + 1.5 * (sw + g0) + sw / 2, 6.6, "played", size=6.8, color=INK2)
    text(ax, 27 + 6 * (sw + g0) + sw / 2, 6.6, "Steer can still change", size=6.8, color=INK2)
    arrow(ax, (65.2, 12.9), (69, 12.9), lw=1.2)
    card(ax, 69, 7.5, 30, 10.8, fc=SHADE, r=1.2)
    text(ax, 84, 12.9, "No model call: YouTube’s\nrecommendations resume\nfrom Steer’s last song", size=7.0)
    save(fig, "harness.png")


# ---------- 3. example trace (scenario 12): every response, with its tool calls ----------
def trace():
    recs = {}
    for l in open(RUN / "results.jsonl"):
        r = json.loads(l); recs[(r["order"], r["side"])] = r
    key = json.load(open(RUN / "judge/key.json"))["12"]
    lab = {s_: l_ for l_, s_ in key.items()}
    v = json.load(open(RUN / "judge/verdict_12.json"))["verdicts"]
    sfit = [bool(x["fits"]) for x in v[lab["steer"]]][:20]
    nfit = [bool(x["fits"]) for x in v[lab["native"]]][:20]
    turns = [g for g in recs[(12, "steer")]["agent"] if g["kind"] in ("message", "review", "handoff")]

    H_ = 3.6
    fig, ax = canvas(H_)                        # y: 0..66.7
    ymax = 100 * H_ / W
    text(ax, 0.5, ymax - 2.2, "Typed while TAEYEON’s “Fine” played:  “Instrumental versions of songs like this.”",
         size=8.2, weight="bold", ha="left")
    hy = ymax - 6.6
    text(ax, 0.5, hy, "WHEN", size=6.8, color=INK2, weight="bold", ha="left")
    text(ax, 19, hy, "TOOL CALLS, IN ORDER  (white = look up, blue = change the queue)", size=6.8, color=INK2, weight="bold", ha="left")
    text(ax, 99.5, hy, "TIME", size=6.8, color=INK2, weight="bold", ha="right")
    short = {"get_related": "related", "get_album_tracks": "album", "search_songs": "search", "get_artist": "artist",
             "get_lyrics": "lyrics", "web_search": "web", "get_comments": "comments"}
    row_h, y = 3.75, hy - 4.0
    for i, g in enumerate(turns):
        if i % 2 == 0:
            ax.add_patch(Rectangle((0, y - row_h / 2), 100, row_h, fc="#f6f8fa", ec="none", zorder=0))
        when = "Reply to request" if g["kind"] == "message" else ("After song 10" if g["kind"] == "handoff" else f"Song {i} starts")
        text(ax, 0.5, y, when, size=7.3, ha="left", weight="bold" if g["kind"] != "review" else "normal")
        text(ax, 99.5, y, f"{g['seconds']:.1f} s", size=7.2, ha="right", color=INK2)
        x = 19
        if g["kind"] == "handoff":
            lbl = f"no model: YouTube’s radio from “{g['seed']['title']}” replaces the rest of the queue"
            text(ax, x, y, lbl, size=7.0, ha="left", color=INK2, style="italic")
        elif not g.get("tool_calls"):
            text(ax, x, y, "no tools: the songs ahead already fit (“ok”)", size=7.0, ha="left", color=INK2, style="italic")
        else:
            calls = g["tool_calls"]
            ordered = [c for c in calls if c["tool"] in short] + [c for c in calls if c["tool"] not in short]
            for c in ordered:
                if c["tool"] in short:
                    lbl, fc, ec, tc = short[c["tool"]], "white", "#aab4be", INK
                else:
                    n = len(c["args"].get("videoIds") or [])
                    lbl = {"remove_from_queue": f"remove {n}", "add_to_queue": f"add {n}", "move_in_queue": "move"}[c["tool"]]
                    fc, ec, tc = STEER, STEER, "white"
                w = 1.1 * len(lbl) + 2.3
                ax.add_patch(FancyBboxPatch((x, y - 1.25), w, 2.5, boxstyle="round,pad=0,rounding_size=0.8", fc=fc, ec=ec, lw=0.7, zorder=3))
                text(ax, x + w / 2, y - 0.05, lbl, size=6.6, color=tc, z=6)
                x += w + 0.8
        y -= row_h
    # outcome tiles
    y -= 1.2
    text(ax, 0.5, y + 0.2, "NEXT 20 SONGS  (filled = the judge says it matches)", size=6.8, color=INK2, weight="bold", ha="left")
    for yy, fits, col, name in ((y - 3.6, sfit, STEER, "Steer"), (y - 7.6, nfit, "#00a383", "Like / dislike")):
        text(ax, 0.5, yy, name, size=7.3, weight="bold", ha="left", color=col)
        for k, f in enumerate(fits):
            ax.add_patch(FancyBboxPatch((19 + k * 3.55, yy - 1.4), 3.0, 2.8, boxstyle="round,pad=0,rounding_size=0.6",
                                        fc=col if f else "white", ec=col if f else "#c3ccd5", lw=0.8))
        text(ax, 99.5, yy, f"{sum(fits)}/20", size=8, weight="bold", ha="right")
    save(fig, "trace.png")


# ---------- 4. headline result (fit + effort + cost) ----------
def overall():
    from matplotlib.transforms import blended_transform_factory as blend
    from matplotlib.colors import to_rgb
    tint = lambda c, k=0.55: tuple(1 - (1 - v) * (1 - k) for v in to_rgb(c))
    # (name, sub, color, taps, cost, window (m, lo, hi), after hand-back (m, lo, hi)); runs/poster + poster_s1, --drop=1
    arms = [("Steer", "small model + our harness", STEER, "6.5 + 3.4", "$0.04", (.637, .439, .822), (.558, .347, .758)),
            ("Claude Opus 5.5", "large model, can only remove", OPUS, "11.6 + 5.9", "$0.51", (.292, .150, .454), (.381, .140, .660)),
            ("Like and dislike", "YouTube Music's buttons, no AI", YTM, "29.9 + 0", "–", (.239, .101, .407), (.354, .150, .572)),
            ("Default radio", "no feedback at all", RADIO, "–", "–", (.135, .018, .285), (.239, .071, .447))]
    fig = plt.figure(figsize=(W, 2.5))
    ax = fig.add_axes([0.30, 0.14, 0.45, 0.69])
    T = blend(fig.transFigure, ax.transData)
    n = len(arms); hb = 0.36
    for i, (a, sub, c, eff, cost, win, aft) in enumerate(arms):
        y = n - 1 - i
        for k, ((m, lo, hi), yy) in enumerate(((win, y + 0.2), (aft, y - 0.2))):
            ax.barh(yy, m, height=hb, color=c if k == 0 else tint(c), ec=c, lw=0 if k == 0 else 1.0, zorder=2)
            ax.plot([lo, hi], [yy, yy], color=INK, lw=1.0, zorder=3)
            for xx in (lo, hi):
                ax.plot([xx, xx], [yy - 0.08, yy + 0.08], color=INK, lw=1.0, zorder=3)
            big = (i == 0 and k == 0)
            ax.text(hi + 0.025, yy, f"{m:.0%}", va="center", fontsize=13 if big else 9.5 if k == 0 else 8.5,
                    fontweight="bold" if k == 0 else "normal", color=INK if k == 0 else INK2, zorder=4)
        b = "bold"
        fig.text(0.015, y + 0.13, a, transform=T, fontsize=10 if i == 0 else 9.3, fontweight=b, color=c if i == 0 else INK, va="center")
        fig.text(0.015, y - 0.22, sub, transform=T, fontsize=7.6, color=INK2, va="center")
        fig.text(0.855, y, eff, transform=T, fontsize=9.5 if i == 0 else 9, ha="center", va="center", fontweight=b if i == 0 else "normal")
        fig.text(0.97, y, cost, transform=T, fontsize=9.5 if i == 0 else 9, ha="center", va="center", fontweight=b if i == 0 else "normal")
    for x, h in ((0.525, "songs that match (95% CI)"), (0.855, "taps + texts"), (0.97, "$/hour")):
        fig.text(x, 0.955, h, fontsize=7.9, color=INK2, ha="center", weight="bold")
    # legend for the two bars
    for x0, k, lbl in ((0.315, 0, "while Steer could change the queue"), (0.315, 1, "after Steer handed back to YouTube")):
        yl = 0.915 if k == 0 else 0.875
        fig.patches.append(FancyBboxPatch((x0, yl - 0.012), 0.022, 0.024, boxstyle="square,pad=0", transform=fig.transFigure,
                                          fc="#5f6b78" if k == 0 else tint("#5f6b78"), ec="#5f6b78", lw=0 if k == 0 else 0.8))
        fig.text(x0 + 0.03, yl, lbl, fontsize=7.6, color=INK, va="center")
    ax.set_xlim(0, 1); ax.set_ylim(-0.55, n - 0.45)
    ax.set_xticks([0, .25, .5, .75, 1], ["0", "25%", "50%", "75%", "100%"], fontsize=8, color=INK2)
    ax.set_yticks([]); ax.grid(axis="x", color="#e4e7eb", lw=0.8, zorder=0)
    for s_ in ax.spines.values(): s_.set_visible(False)
    ax.tick_params(axis="x", length=0)
    fig.text(0.525, 0.015, "the other approaches are scored on the same songs: 198 before hand-back, 82 after",
             fontsize=7.4, color=INK2, ha="center")
    save(fig, "overall.png")


# ---------- 5. by request type ----------
def by_type():
    from matplotlib.transforms import blended_transform_factory as blend
    rows = [("More by this artist", 3, .98, .17, .15, .08),
            ("Same album / OST", 3, .40, .00, .08, .00),
            ("Instrumental versions", 3, .47, .18, .05, .00),
            ("Older songs like this", 2, .30, .22, .25, .05),
            ("Same vibe, other language", 1, .90, .90, .85, .75),
            ("More variety", 1, .75, 1.00, .90, .80),
            ("Same mood, more upbeat", 1, .15, .40, .35, .25)]
    arms = [("Steer", STEER, "o", 9.5), ("Opus", OPUS, "s", 7), ("Like and dislike", YTM, "D", 6.5), ("Default radio", RADIO, "^", 7.5)]
    fig = plt.figure(figsize=(W, 2.0))
    ax = fig.add_axes([0.40, 0.17, 0.57, 0.67])
    T = blend(fig.transFigure, ax.transData)
    n = len(rows)
    for i, r in enumerate(rows):
        y = n - 1 - i
        ax.axhspan(y - 0.32, y + 0.32, xmin=0, xmax=1, color="#f3f5f8", zorder=0, lw=0)
        vals = r[2:]
        ax.plot([min(vals), max(vals)], [y, y], color="#c3ccd5", lw=1.2, zorder=1)
        for j in (3, 2, 1, 0):
            nm, c, mk, ms = arms[j]
            ax.plot(vals[j], y + (0 if j == 0 else (j - 2) * 0.17), marker=mk, ms=ms, color=c, mec="white", mew=1.0,
                    zorder=5 if j == 0 else 3, ls="none")
        fig.text(0.385, y, r[0], transform=T, fontsize=8.6, ha="right", va="center", color=INK)
        fig.text(0.385, y - 0.001, "", transform=T)
    ax.set_xlim(-0.04, 1.04); ax.set_ylim(-0.55, n - 0.45)
    ax.set_xticks([0, .5, 1], ["0", "50%", "100%"], fontsize=8, color=INK2); ax.set_yticks([])
    for s_ in ax.spines.values(): s_.set_visible(False)
    ax.tick_params(axis="x", length=0)
    hs = [plt.Line2D([], [], marker=mk, ms=ms, color=c, mec="white", ls="none", label=nm) for nm, c, mk, ms in arms]
    fig.legend(handles=hs, loc="upper center", ncol=4, fontsize=8.2, frameon=False, bbox_to_anchor=(0.55, 1.0),
               handletextpad=0.15, columnspacing=1.0)
    fig.text(0.685, 0.01, "share of songs that match, by request (3, 3, 3, 2, 1, 1, 1 sessions)", fontsize=7.4, color=INK2, ha="center")
    save(fig, "by_type.png")


if __name__ == "__main__":
    system(); harness(); trace(); overall(); by_type()
    print("ok")
