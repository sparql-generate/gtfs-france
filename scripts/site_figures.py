"""Static figures of the GTFS France site (matplotlib, SVG and PNG), drawn from scripts/site_model.py.

The encodings are those of the figures of the paper: a fixed order of the engines, one colour per
engine, and one symbol per status (filled circle: finished; hollow circle: output differs;
right-pointing triangle at the limit: over the time limit; thick cross: out of memory; letter e:
engine error; dash: mapping not read; small dot: not run).

    panels   one panel per engine, time against distinct triples (as c06 of the paper)
    lanes    one lane per challenge, one sub-row per engine (as c01 of the paper, in seconds:
             GTFS-Madrid-Bench reference times are not in the results of this repository, so
             there is no Madrid fit to divide by)
    largest  per series, the largest task finished and the smallest over a limit (as b06)
    feeds    what the real feeds have that the copies of GTFS-Madrid-Bench do not (as b07,
             without the Madrid row)
    key      the status symbols

These renders are the figures of the pages without JavaScript; results.js draws the filterable
panels and lanes in the browser from results.json, with the same encodings.
"""
import collections
import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import Rectangle  # noqa: E402

import site_model as M  # noqa: E402

W = 7.2
INK, INK2, INK3, GRID = "#191919", "#666666", "#9c9c9c", "#e6e6e6"
GCOL = {"official": "#257de0", "C4": "#f47230", "C6": "#00b894", "C7": "#6a4ce2", "C1": "#0b5d3b", "C2": "#0b5d3b",
        "C3": "#0b5d3b", "madrid": INK}
GOTHER = "#8a8a8a"
GROUP_LABEL = [("official", "official mapping, controls"), ("C4", "C4 one mapping per feed"), ("C6", "C6 view join"),
               ("C7", "C7 lists"), ("C1", "C1 to C3 (hand-written queries)"), ("other", "C5, C8, C9, C10")]

plt.rcParams.update({
    "font.family": "sans-serif", "font.sans-serif": ["Liberation Sans", "DejaVu Sans"], "font.size": 8,
    "axes.labelsize": 8, "axes.titlesize": 8.5, "xtick.labelsize": 7.5, "ytick.labelsize": 7.5, "legend.fontsize": 7.5,
    "axes.linewidth": 0.5, "axes.edgecolor": INK2, "axes.labelcolor": INK, "xtick.color": INK2, "ytick.color": INK2,
    "text.color": INK, "svg.fonttype": "none", "figure.facecolor": "white", "savefig.facecolor": "white",
    "svg.hashsalt": "gtfs-france",      # the same SVG for the same data (stable ids)
})
TOK = matplotlib.ticker.NullLocator


def gcol(ch):
    return GCOL.get(ch, GOTHER)


def sym(ax, x, y, st, col, ms=4.2, shape="o", zorder=5):
    """The one symbol of a status."""
    if st == "finished":
        ax.plot([x], [y], marker=shape, markersize=ms, linestyle="none", markerfacecolor=col, markeredgecolor=col,
                markeredgewidth=0.4, zorder=zorder, clip_on=False)
    elif st == "differs":
        ax.plot([x], [y], marker=shape, markersize=ms, linestyle="none", markerfacecolor="white", markeredgecolor=col,
                markeredgewidth=1.0, zorder=zorder, clip_on=False)
    elif st == "timeout":
        ax.plot([x], [y], marker=">", markersize=ms + 1, linestyle="none", markerfacecolor=col, markeredgecolor=col,
                markeredgewidth=0.3, zorder=zorder, clip_on=False)
    elif st == "oom":
        ax.plot([x], [y], marker="X", markersize=ms + 1, linestyle="none", markerfacecolor=col, markeredgecolor="white",
                markeredgewidth=0.3, zorder=zorder, clip_on=False)
    elif st == "error":
        ax.text(x, y, "e", ha="center", va="center", fontsize=8.5, fontweight="bold", color=col, zorder=zorder, clip_on=False)
    elif st == "notread":
        ax.text(x, y, "–", ha="center", va="center", fontsize=8.5, fontweight="bold", color=INK2, zorder=zorder, clip_on=False)
    elif st == "notrun":
        ax.plot([x], [y], marker=".", markersize=3, linestyle="none", color=INK3, zorder=zorder, clip_on=False)


def status_key(fig, y=0.0, loc="lower center", ncol=7):
    items = [(dict(marker="o", markerfacecolor=INK2, markeredgecolor=INK2), "finished"),
             (dict(marker="o", markerfacecolor="white", markeredgecolor=INK2, markeredgewidth=1.0), "output differs"),
             (dict(marker=">", markerfacecolor=INK2, markeredgecolor=INK2, markersize=5.5), "over time limit"),
             (dict(marker="X", markerfacecolor=INK2, markeredgecolor=INK2, markersize=5.5), "out of memory"),
             (dict(marker=r"$e$", color=INK2, markersize=6), "engine error"),
             (dict(marker=r"$-$", color=INK2, markersize=6), "mapping not read"),
             (dict(marker=".", color=INK3, markersize=5), "not run")]
    h = [plt.Line2D([], [], linestyle="none", **dict(dict(markersize=4.5), **k)) for k, _ in items]
    return fig.legend(h, [t for _, t in items], loc=loc, bbox_to_anchor=(0.5, y), ncol=ncol, frameon=False,
                      handletextpad=0.2, columnspacing=1.0, borderaxespad=0, handlelength=1.0)


def clean(ax, grid="both"):
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    if grid:
        ax.grid(True, axis=grid, which="major", color=GRID, linewidth=0.4)
    ax.set_axisbelow(True)


def save(fig, out, name):
    os.makedirs(out, exist_ok=True)
    paths = []
    for ext, kw in (("svg", dict(metadata={"Date": None})), ("png", dict(dpi=130))):
        p = os.path.join(out, "%s.%s" % (name, ext))
        fig.savefig(p, **kw)
        paths.append(p)
    plt.close(fig)
    return paths


def fmt_n(n):
    if n >= 1e6:
        return "%.0fM" % (n / 1e6)
    if n >= 1e3:
        return "%.0fk" % (n / 1e3)
    return "%d" % n


# ---------------------------------------------------------------------------------- panels
def panels(rows, engines, out, name="panels"):
    """One panel per engine: seconds against the distinct triples of the task (log axes)."""
    rows = [r for r in rows if r["fig"] and r["n"]]
    engines = [e for e in engines if any(r["engine"] == e for r in rows)]
    if not engines:
        return []
    nc = 3
    nr = (len(engines) + 1 + nc - 1) // nc
    fig, axes = plt.subplots(nr, nc, figsize=(W, 2.05 * nr + 0.6), sharex=True, sharey=True, squeeze=False)
    ns = [r["n"] for r in rows]
    x0, x1 = min(ns) / 2.5, max(ns) * 2.5
    ts = [r["t"] for r in rows if r["t"]] + [r["limit"] for r in rows if r["limit"]]
    y0, y1 = max(min(ts) / 2.5, 0.01), max(ts) * 12
    top, bot = y1 / 2.2, y0 * 1.5
    for ax, e in zip(axes.flat, engines):
        ax.set_xscale("log")
        ax.set_yscale("log")
        ax.set_xlim(x0, x1)
        ax.set_ylim(y0, y1)
        clean(ax)
        ax.set_title(M.MPL_NAME.get(e, e), loc="left", fontweight="bold", pad=2)
        mine = [r for r in rows if r["engine"] == e]
        vids = sorted({r["vid"] for r in mine})
        shapes = dict(zip(vids, ["o", "s", "D", "^", "v", "P"]))
        lim = collections.defaultdict(list)
        for r in mine:
            if r["limit"]:
                lim[r["limit"]].append(r["n"])
        for L, nn in sorted(lim.items()):
            ax.plot([min(nn) / 1.4, max(nn) * 1.4], [L, L], color=INK, linewidth=0.8, linestyle=(0, (4, 1.6)), zorder=1.5)
            ax.text(min(nn) / 1.4, L * 1.15, "%g s" % L, fontsize=7, color=INK2, ha="left", va="bottom")
        for r in mine:
            st, col = r["status"], gcol(r["challenge"])
            if r["t"] is not None:
                sym(ax, r["n"], r["t"], st, col, shape=shapes.get(r["vid"], "o"))
            elif st in ("oom", "error"):
                sym(ax, r["n"], top, st, col)
            else:
                sym(ax, r["n"], bot, st, col)
        if len(vids) > 1:
            h = [plt.Line2D([], [], marker=shapes[v], linestyle="none", markersize=4, color=INK2) for v in vids]
            ax.legend(h, [v.split("@", 1)[1][:28] for v in vids], loc="lower right", fontsize=6.5, frameon=False,
                      handletextpad=0.2, borderaxespad=0.1)
        ax.xaxis.set_minor_locator(TOK())
        ax.yaxis.set_minor_locator(TOK())
    for ax in list(axes.flat)[len(engines):]:
        ax.axis("off")
    lax = list(axes.flat)[len(engines)] if len(engines) < nr * nc else None
    h = [plt.Line2D([], [], marker="o", markersize=5, linestyle="none", color=gcol(g)) for g, _ in GROUP_LABEL]
    h.append(plt.Line2D([], [], color=INK, linewidth=0.8, linestyle=(0, (4, 1.6))))
    labs = [lab for _, lab in GROUP_LABEL] + ["time limit"]
    if lax is not None:
        lax.legend(h, labs, loc="upper left", frameon=False, borderaxespad=0)
        lax.text(0, 0.02, "top strip: out of memory, engine error;\nbottom strip: mapping not read, not run",
                 fontsize=7, color=INK2, transform=lax.transAxes, va="bottom")
    for ax in axes[-1]:
        if ax.axison:
            ax.set_xlabel("distinct triples of the task")
    for ax in axes[:, 0]:
        ax.set_ylabel("seconds")
    fig.subplots_adjust(left=0.09, right=0.99, top=0.96, bottom=0.11 if nr > 2 else 0.17, hspace=0.32, wspace=0.08)
    status_key(fig)
    return save(fig, out, name)


# ---------------------------------------------------------------------------------- lanes
def lane_of(r):
    if r["challenge"] == "official":
        if r["role"] == "control":
            return "controls"
        return "official: cities" if r["series"] == "cities" else "official: k, rail"
    return r["challenge"]


LANES = [("official: cities", "official, cities"), ("official: k, rail", "official, k and rail"),
         ("controls", "controls of C5, C9"), ("C1", "C1 source named by a value"), ("C2", "C2 order of rows"),
         ("C3", "C3 nested JSON"), ("C4", "C4 one mapping per feed"), ("C5", "C5 shape join"),
         ("C6", "C6 view join"), ("C7", "C7 lists"), ("C8", "C8 nested records"), ("C9", "C9 function"),
         ("C10", "C10 raw codes"), ("madrid", "GTFS-Madrid-Bench")]
NOTIME = ("oom", "error", "notread", "notrun")


def lanes(rows, engines, out, name="lanes"):
    """One lane per challenge, one sub-row per (engine, version) of the lane, in the fixed order:
    seconds (log), and the runs without a time in slots at the right."""
    rows = [r for r in rows if r["fig"]]
    present = [(k, lab) for k, lab in LANES if any(lane_of(r) == k for r in rows)]
    if not present:
        return []
    layout, y = [], 0.0
    for k, lab in present:
        units = sorted({(r["engine"], r["vid"]) for r in rows if lane_of(r) == k},
                       key=lambda u: (M.engine_order(u[0]), u[1]))
        layout.append((k, lab, units, y))
        y += len(units) + 1.2
    H = 1.2 + 0.12 * y
    fig = plt.figure(figsize=(W, H))
    axA = fig.add_axes([0.26, 0.8 / H, 0.5, 1 - 1.1 / H])
    axC = fig.add_axes([0.79, 0.8 / H, 0.19, 1 - 1.1 / H], sharey=axA)
    ts = [r["t"] for r in rows if r["t"]] + [r["limit"] for r in rows if r["limit"]]
    axA.set_xscale("log")
    axA.set_xlim(max(min(ts) / 2, 0.01), max(ts) * 2)
    axA.set_ylim(y - 0.6, -0.8)
    maxslot = 1
    for i, (k, lab, units, y0) in enumerate(layout):
        if i % 2 == 0:
            for a in (axA, axC):
                a.axhspan(y0 - 0.6, y0 + len(units) - 0.4, color="#f5f5f5", zorder=0, linewidth=0)
        axA.text(-0.02, y0 + (len(units) - 1) / 2, lab, transform=axA.get_yaxis_transform(), ha="right", va="center",
                 fontsize=7.5, fontweight="bold")
        tasks = sorted({(r["workload"], r["scale"]) for r in rows if lane_of(r) == k},
                       key=lambda t: (t[0], M.level_key(M.classify(t[0])[2], t[1])))
        maxslot = max(maxslot, len(tasks))
        for j, (e, vid) in enumerate(units):
            yy = y0 + j
            col = M.color(e, engines)
            axA.axhline(yy, color="#e8e8e8", linewidth=0.3, zorder=0.5)
            axA.plot([0.005], [yy], marker="o", markersize=3, color=col, transform=axA.get_yaxis_transform(), clip_on=False)
            if sum(1 for u in units if u[0] == e) > 1:
                axA.text(0.015, yy, vid.split("@", 1)[1][:30], transform=axA.get_yaxis_transform(), fontsize=6,
                         color=INK2, va="center", ha="left")
            for r in rows:
                if lane_of(r) != k or r["engine"] != e or r["vid"] != vid:
                    continue
                if r["status"] in NOTIME or r["t"] is None:
                    sym(axC, tasks.index((r["workload"], r["scale"])), yy, r["status"], col)
                else:
                    sym(axA, r["t"], yy, r["status"], col)
    for L in sorted({r["limit"] for r in rows if r["limit"]}):
        axA.axvline(L, color=INK, linewidth=0.6, linestyle=(0, (4, 1.6)), zorder=1)
    axA.set_yticks([])
    axC.set_xlim(-0.6, maxslot - 0.4)
    axC.set_xticks([])
    for a in (axA, axC):
        for s in ("top", "right", "left"):
            a.spines[s].set_visible(False)
        a.tick_params(axis="y", length=0, labelleft=False)
    axA.xaxis.set_minor_locator(TOK())
    axA.set_xlabel("seconds (dashed: time limits)", loc="left")
    axC.set_xlabel("no time: one slot per task", loc="left")
    used = [e for e in engines if any(r["engine"] == e for r in rows)]
    h = [plt.Line2D([], [], marker="o", markersize=4.5, linestyle="none", color=M.color(e, engines)) for e in used]
    fig.legend(h, ["%d %s" % (i + 1, M.MPL_NAME.get(e, e)) for i, e in enumerate(used)], loc="upper center",
               bbox_to_anchor=(0.5, 0.999), ncol=min(len(used), 6), frameon=False, handletextpad=0.1,
               columnspacing=0.8, borderaxespad=0)
    status_key(fig)
    return save(fig, out, name)


# ---------------------------------------------------------------------------------- largest
SERIES6 = [("official mapping", lambda r: r["challenge"] == "official" and r["role"] == "official"),
           ("C4 one mapping per feed", lambda r: r["challenge"] == "C4"),
           ("C5 shape join", lambda r: r["challenge"] == "C5"), ("C6 view join", lambda r: r["challenge"] == "C6"),
           ("C7 lists", lambda r: r["challenge"] == "C7"), ("C8 nested records", lambda r: r["challenge"] == "C8"),
           ("C9 function in a subject", lambda r: r["challenge"] == "C9"),
           ("C10 raw codes", lambda r: r["challenge"] == "C10")]


def largest(rows, engines, out, name="largest"):
    """Per series and engine: the largest task finished within the limits and the smallest one
    over a limit (time or memory), with a line between the two."""
    rows = [r for r in rows if r["fig"] and r["n"] and r["engine"] in M.RML_ENGINES]
    ser = [(lab, p) for lab, p in SERIES6 if any(p(r) for r in rows)]
    used = [e for e in engines if any(r["engine"] == e for r in rows)]
    if not ser or not used:
        return []
    fig, ax = plt.subplots(figsize=(W, 1.0 + 0.55 * len(ser)))
    ax.set_xscale("log")
    ns = [r["n"] for r in rows]
    ax.set_xlim(min(ns) / 3, max(ns) * 3)
    ax.set_ylim(len(ser) - 0.45, -0.6)
    clean(ax, "x")
    ax.spines["left"].set_visible(False)
    for i, (lab, pred) in enumerate(ser):
        if i:
            ax.axhline(i - 0.5, color=GRID, linewidth=0.4)
        rs = [r for r in rows if pred(r)]
        for j, e in enumerate(used):
            y = i + (j - (len(used) - 1) / 2) * 0.11
            col = M.color(e, engines)
            mine = [r for r in rs if r["engine"] == e]
            fin = [r for r in mine if r["status"] in ("finished", "differs")]
            fl = [r for r in mine if r["status"] in ("timeout", "oom")]
            if fin:
                big = max(fin, key=lambda r: r["n"])
                sym(ax, big["n"], y, big["status"], col, ms=4)
            if fl:
                small = min(fl, key=lambda r: r["n"])
                ax.plot([small["n"]], [y], marker="x", markersize=4, color=col, markeredgewidth=1.0, linestyle="none")
                if fin and small["n"] > big["n"]:
                    ax.plot([big["n"], small["n"]], [y, y], color=col, linewidth=0.8, alpha=0.7, zorder=2)
    ax.set_yticks(range(len(ser)))
    ax.set_yticklabels([s[0] for s in ser])
    ax.tick_params(axis="y", length=0)
    ax.xaxis.set_minor_locator(TOK())
    ax.xaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: fmt_n(v)))
    ax.set_xlabel("distinct triples of the task", loc="left")
    h = [plt.Line2D([], [], marker="o", markersize=4.5, linestyle="none", color=M.color(e, engines)) for e in used]
    fig.legend(h, [M.MPL_NAME[e] for e in used], loc="upper center", bbox_to_anchor=(0.5, 0.995), ncol=len(used),
               frameon=False, handletextpad=0.1, columnspacing=0.8, borderaxespad=0)
    k = [plt.Line2D([], [], marker="o", markersize=4.5, linestyle="none", color=INK2),
         plt.Line2D([], [], marker="o", markersize=4.5, linestyle="none", markerfacecolor="white", markeredgecolor=INK2),
         plt.Line2D([], [], marker="x", markersize=4.5, linestyle="none", color=INK2, markeredgewidth=1.0)]
    fig.legend(k, ["largest task finished", "largest finished, output differs", "smallest task over a limit"],
               loc="lower center", ncol=3, frameon=False, bbox_to_anchor=(0.5, 0.0), borderaxespad=0)
    fig.subplots_adjust(left=0.24, right=0.99, top=1 - 0.45 / fig.get_figheight(), bottom=0.85 / fig.get_figheight())
    return save(fig, out, name)


# ---------------------------------------------------------------------------------- feeds
def feeds(root, out, name="real-feeds"):
    """The input rows of every scale by table, and the schema of the feeds of the catalogue."""
    scales = M.read_csv(os.path.join(root, "snapshot", "scales.csv"))
    stats = M.read_csv(os.path.join(root, "snapshot", "stats.csv"))
    facts = M.read_json(os.path.join(root, "snapshot", "facts.json"))
    if not facts:
        return []
    per = {}
    for s in stats:
        per.setdefault(s["feed"], {})[s["table"]] = int(s["rows"])

    def cat(rows):
        return (rows.get("STOP_TIMES", 0), rows.get("SHAPES", 0), rows.get("CALENDAR_DATES", 0),
                sum(v for k, v in rows.items() if k not in ("STOP_TIMES", "SHAPES", "CALENDAR_DATES")))
    recs = []
    order = [s for s in scales if s["series"] == "cities"] + [s for s in scales if s["series"] == "k"] + \
            [s for s in scales if s["series"] == "rail"]
    for sc in order:
        fs = sc["feeds"].split()
        tot = collections.Counter()
        for f in fs:
            for t, r in per.get(f, {}).items():
                tot[t] += r
        mx = max([facts["shapes"].get(f, {}).get("max_points", 0) for f in fs] or [0])
        trips = sum(facts["stop_times"].get(f, {}).get("trips", 0) for f in fs)
        unt = sum(facts["stop_times"].get(f, {}).get("unordered_trips", 0) for f in fs)
        recs.append((M.level_label(sc["series"], sc["scale"]), len(fs), cat(tot), mx, trips, unt))
    fig = plt.figure(figsize=(W, 6.4))
    ax = fig.add_axes([0.25, 0.40, 0.36, 0.5])
    cols = ["#257de0", "#f47230", "#00b894", "#c4c4c4"]
    names = ["stop times", "shape points", "calendar dates", "other tables"]
    for i, (lab, nf, c4, mx, trips, unt) in enumerate(recs):
        tot = sum(c4) or 1
        left = 0
        for v, col in zip(c4, cols):
            ax.barh(i, v / tot, left=left, height=0.78, color=col, edgecolor="white", linewidth=0.3)
            left += v / tot
        ax.text(1.04, i, fmt_n(sum(c4)), ha="left", va="center", fontsize=7.5, color=INK2)
        ax.text(1.42, i, "%d" % nf, ha="right", va="center", fontsize=7.5, color=INK2)
        ax.text(1.8, i, "%d" % mx if mx else "–", ha="right", va="center", fontsize=7.5, color=INK2)
        ax.text(2.2, i, ("%.0f %%" % (100 * unt / trips)) if trips else "", ha="right", va="center", fontsize=7.5, color=INK2)
    ax.set_xlim(0, 1)
    ax.set_ylim(len(recs) - 0.4, -1.3)
    ax.set_yticks(range(len(recs)))
    ax.set_yticklabels([r[0] for r in recs])
    ax.tick_params(axis="y", length=0)
    ax.set_xticks([0, 0.5, 1])
    ax.set_xticklabels(["0", "50 %", "100 %"])
    for s in ("top", "right", "left"):
        ax.spines[s].set_visible(False)
    for x, t in ((1.04, "input\nrows"), (1.42, "feeds"), (1.8, "max points\nper shape"), (2.2, "trips out\nof order")):
        ax.text(x, -0.95, t, ha="left" if x < 1.1 else "right", va="bottom", fontsize=7.5, fontweight="bold", linespacing=0.95)
    ax.legend([Rectangle((0, 0), 1, 1, facecolor=c) for c in cols], names, loc="lower left", bbox_to_anchor=(-0.02, 1.08),
              ncol=4, frameon=False, handlelength=0.9, handletextpad=0.3, columnspacing=0.8, borderaxespad=0)
    ax.set_xlabel("share of the input rows of the scale", loc="left")
    sch = facts["schema"]
    nf = sch["feeds"]
    mf = sch["missing_files"]
    items = [("no frequencies.txt", mf.get("frequencies.txt", 0)), ("no feed_info.txt", mf.get("feed_info.txt", 0)),
             ("no shapes.txt", mf.get("shapes.txt", 0)), ("no calendar.txt", mf.get("calendar.txt", 0)),
             ("no calendar_dates.txt", mf.get("calendar_dates.txt", 0)),
             ("stop times out of order", facts["summary"]["feeds_with_unordered_trips"]),
             ("shape points out of order", facts["summary"]["feeds_with_unordered_shapes"])]
    ax2 = fig.add_axes([0.25, 0.075, 0.36, 0.2])
    for i, (lab, v) in enumerate(items):
        ax2.barh(i, v, height=0.7, color="#257de0")
        ax2.text(v + nf * 0.02, i, "%d" % v, va="center", fontsize=7.5)
    ax2.set_xlim(0, nf)
    ax2.set_ylim(len(items) - 0.4, -0.6)
    ax2.set_yticks(range(len(items)))
    ax2.set_yticklabels([i[0] for i in items])
    ax2.tick_params(axis="y", length=0)
    for s in ("top", "right", "left"):
        ax2.spines[s].set_visible(False)
    ax2.set_xlabel("number of feeds, of the %d feeds of the catalogue" % nf, loc="left")
    return save(fig, out, name)


def key(out, name="status-key"):
    fig = plt.figure(figsize=(W, 0.45))
    status_key(fig, y=0.5, loc="center")
    return save(fig, out, name)
