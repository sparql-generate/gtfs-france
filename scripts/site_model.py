"""The results model of the GTFS France site: the perf.csv files of results/ read into one list
of records, one per measured (campaign, workload, scale, engine, version).

Standard library only. Used by scripts/build_site.py (pages, results.json), scripts/site_figures.py
(static renders) and scripts/quarterly.py (the summaries posted on the submission issues).

Campaigns
---------
A directory of results/ belongs to a campaign by its name:

* ``results/<YYYY-Qn>/`` is the quarterly campaign of that quarter (MAINTENANCE.md). Its
  ``perf.csv`` holds the rows measured in the quarter; its ``carried.csv`` (written by
  scripts/quarterly.py when the measurement context did not change) holds the rows carried
  forward from earlier quarters, each with the campaign it was measured in (``measured_in``);
  ``campaign.json`` records the context, the mode (full or incremental) and its reasons.
* any other directory whose name contains a date ``YYYY-MM-DD`` belongs to the provisional
  campaign of that date (the runs before the quarterly cycle); its directories are merged.

The unit of the data is the pair (engine, version): one engine may have several versions in a
campaign or across campaigns. In each campaign, a (workload, scale, engine, version) keeps its
latest row. The default view keeps, for each (campaign, workload, scale, engine), the row of the
latest version of the engine (the version measured last) that has one.
"""
import csv
import glob
import json
import os
import re

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

# ---------------------------------------------------------------------------------- engines
# The fixed order of the figures: the seven RML engines, then the engines of C1 to C3.
ENGINES = ["morph-kgc", "flexrml", "sdm-rdfizer", "burp", "rmlmapper", "sg-java-translated",
           "pysparql-generate-translated", "sg-java", "pysparql-generate", "sparql-anything", "shexml"]
RML_ENGINES = ENGINES[:7]
NAME = {"morph-kgc": "Morph-KGC", "flexrml": "FlexRML", "sdm-rdfizer": "SDM-RDFizer", "burp": "BURP",
        "rmlmapper": "RMLMapper", "sg-java-translated": "SG<sup>t</sup>",
        "pysparql-generate-translated": "pySG<sup>t</sup>", "sg-java": "SPARQL-Generate",
        "pysparql-generate": "pysparql-generate", "sparql-anything": "SPARQL Anything", "shexml": "ShExML"}
TEXT_NAME = {e: n.replace("<sup>t</sup>", "^t") for e, n in NAME.items()}
MPL_NAME = {e: n.replace("<sup>t</sup>", "$^t$") for e, n in NAME.items()}
LONG = {"sg-java-translated": "SPARQL-Generate on the RML mapping translated by rml2sparql-generate",
        "pysparql-generate-translated": "pysparql-generate on the RML mapping translated by rml2sparql-generate",
        "sg-java": "SPARQL-Generate, queries written by hand (C1 to C3)",
        "pysparql-generate": "pysparql-generate, queries written by hand (C1 to C3)"}
COLOR = dict(zip(ENGINES, ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2",
                           "#0b5d3b", "#3b2a8c", "#9a4f00", "#6b6b6b"]))
EXTRA_COLORS = ["#1b9aaa", "#c0392b", "#7f8c8d", "#8e44ad"]   # engines not listed above

# The engines that do not read a mapping of a workload (no RML-LV, no RML-CC): their cells are
# "mapping not read", whatever the harness recorded. RMLMapper (8.1.0 and development 86e961d7):
# "The Logical Source does not have a source" on the 31 test cases of RML-LV, as on C5 and C7.
NOT_READ = {"morph-kgc": ("lv-join", "lists", "catalog"), "flexrml": ("lv-join", "lists", "catalog"),
            "rmlmapper": ("lv-join", "catalog")}

# The references set by the maintainer's review of the outputs that differ (MAINTENANCE.md):
# results/<campaign>/references.csv gives, per workload and scale, the fingerprint of the
# reference output where it is not the output of the reference engine (Morph-KGC), with its rule.
# Filled by load(): (workload, scale) -> set of sha256.
ADJUDICATED = {}


def read_references(results):
    refs = {}
    for name in sorted(os.listdir(results)) if os.path.isdir(results) else ():
        p = os.path.join(results, name, "references.csv")
        if os.path.exists(p):
            for r in read_csv(p):
                refs.setdefault((r["workload"], r["scale"]), set()).add(r["sha256"])
    return refs

# ---------------------------------------------------------------------------------- statuses
# symbol id -> (label, description); the symbols are drawn by figures.py and results.js
STATUSES = [
    ("finished", "finished", "filled circle: finished, output equal to the reference output"),
    ("differs", "output differs", "hollow circle: finished, output differs from the reference output"),
    ("timeout", "over time limit", "right-pointing triangle at the limit: over the time limit"),
    ("oom", "out of memory", "thick cross: out of memory"),
    ("error", "engine error", "letter e: the engine stopped with an error"),
    ("notread", "mapping not read", "dash: the engine does not read this mapping (RML-LV, RML-CC)"),
    ("notrun", "not run", "small dot: not run (over a limit at a smaller scale of the same workload)"),
]
STATUS_LABEL = {s: lab for s, lab, _ in STATUSES}
TEXT_SYMBOL = {"finished": "●", "differs": "○", "timeout": "▶", "oom": "✖", "error": "e", "notread": "–",
               "notrun": "·"}
# raw status of perf.csv -> symbol (DNF and OOM "at a smaller scale" are not run, see symbol())
RAW_STATUS = {"ok": "finished", "wrong-output": "differs", "DNF": "timeout", "OOM": "oom", "error": "error",
              "interrupted": "notrun", "not-run": "notrun", "": "notrun"}

# ---------------------------------------------------------------------------------- challenges
CHALLENGES = [
    ("official", "official mapping and controls"),
    ("C1", "C1 a source named by a value"), ("C2", "C2 order of rows (geometry, trip bounds)"),
    ("C3", "C3 nested JSON of the catalogue (quality)"), ("C4", "C4 one mapping per feed"),
    ("C5", "C5 view join (RML-LV)"), ("C6", "C6 lists (RML-CC)"), ("C7", "C7 nested records (RML-LV)"),
    ("C8", "C8 functions (RML-FNML)"), ("shapes", "shapes self-join (candidate)"),
    ("madrid", "GTFS-Madrid-Bench (reference)"),
]
CHALLENGE_LABEL = dict(CHALLENGES)
MADRID_WORKLOADS = {"gtfs", "gtfs-inverted", "gtfs-denorm-k6"}


def classify(workload):
    """-> (challenge, role, series) of a workload; role: official, control, challenge, candidate
    (the join of the shape points with their shape: measured, without a decisive gap, not a
    challenge; its key "shapes" takes the place of a challenge in the lists and figures)."""
    if workload in MADRID_WORKLOADS:
        return "madrid", "official", "madrid"
    w = workload[len("gtfs-france-"):] if workload.startswith("gtfs-france-") else workload
    if w == "catalog":
        return "C7", "challenge", "catalog"
    series, _, rest = w.partition("-")
    if rest == "":
        return "official", "official", series
    table = {"feeds": ("C4", "challenge"), "shapes": ("shapes", "candidate"), "shapes0": ("official", "control"),
             "lv-join": ("C5", "challenge"), "lists": ("C6", "challenge"), "fn-subject": ("C8", "challenge"),
             "fn-subject-nojoin": ("C8", "challenge"), "fn-subject0": ("official", "control"),
             "fn-subject0-nojoin": ("official", "control"), "raw": ("C8", "challenge"),
             "stops": ("C1", "challenge"), "geometry": ("C2", "challenge"), "trip-bounds": ("C2", "challenge"),
             "issues": ("C3", "challenge")}
    ch, role = table.get(rest, ("other", "challenge"))
    return ch, role, series


SERIES_LABEL = {"cities": "cities", "k": "k feeds", "rail": "rail core", "catalog": "catalogue",
                "madrid": "GTFS-Madrid-Bench"}
SHORT_CITY = {1: "Bastia", 2: "Niort", 3: "Saint-Étienne", 4: "Toulouse", 5: "Rennes", 6: "Lyon",
              7: "Auvergne-Rhône-Alpes", 8: "Paris", 9: "whole territory"}


def level_label(series, scale):
    s = str(scale)
    if series == "cities":
        try:
            return "cities %s %s" % (s, SHORT_CITY[int(s)])
        except (ValueError, KeyError):
            return "cities %s" % s
    if series == "k":
        return "k %s" % s
    if series == "rail":
        return "rail core"
    if series == "catalog":
        return "catalogue ×%s" % s
    if series == "madrid":
        return "Madrid ×%s" % s
    return "%s %s" % (series, s)


def level_key(series, scale):
    order = {"cities": 0, "k": 1, "rail": 2, "catalog": 3, "madrid": 4}
    try:
        n = float(scale)
    except ValueError:
        n = 0.0
    return (order.get(series, 9), n)


# ---------------------------------------------------------------------------------- versions
# Commits of our own components named by their release tag (scripts/site_releases.csv, checked
# with `git tag --points-at`); a commit without a tag keeps its short hash.
RELEASES_CSV = os.path.join(os.path.dirname(os.path.abspath(__file__)), "site_releases.csv")


def releases(path=RELEASES_CSV):
    out = {}
    if os.path.exists(path):
        with open(path, newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                out[(r["component"], r["commit"])] = r["release"]
    return out


def _release(component, commit, rel):
    for (c, h), v in rel.items():
        if c == component and (h.startswith(commit) or commit.startswith(h)):
            return v
    return commit[:10]


def count_patches(text):
    """The number of patches in the patch list of a version string ('main <hash>' is the base,
    not a patch); the subjects are cut, so they are split before a capital letter."""
    items = [x for x in re.split(r",\s+(?=[A-Z])", text) if x.strip() and not re.match(r"^main [0-9a-f]{7,}", x.strip())]
    return len(items)


def short_version(engine, version, rel=None):
    """A short label of a version string of perf.csv, by release name (the full string stays in
    the data): '2.6.4 (release) + rml2sparql-generate d81cdee' -> '2.6.4 + rml2sg 0.5.4'."""
    rel = releases() if rel is None else rel
    v = (version or "").strip()
    npatch = None
    m = re.match(r"^(.*?)\s*\[patches:\s*(.*?)\]?\s*$", v, re.S)
    if m:
        v, npatch = m.group(1).strip(), count_patches(m.group(2))
    v = re.sub(r"^pysparql-generate ([0-9a-f]{7,40})\b", lambda m: _release("pysparql-generate", m.group(1), rel), v)
    v = re.sub(r"rml2sparql-generate ([0-9a-f]{7,40})\b", lambda m: "rml2sg " + _release("rml2sparql-generate", m.group(1), rel), v)
    v = v.replace(" (release)", "")
    if npatch is not None:
        v += " + %d patch%s" % (npatch, "" if npatch == 1 else "es")
    return v or "unknown"


def patches_of(version):
    """The subjects of the patches recorded in a version string, as written (may be cut)."""
    m = re.search(r"\[patches:\s*(.*)\]\s*$", version or "", re.S)
    return m.group(1).strip() if m else ""


# Our own engines (SPARQL-Generate, pysparql-generate): only their latest version is shown.
OWN = ("sg-java", "sg-java-translated", "pysparql-generate", "pysparql-generate-translated")


# ---------------------------------------------------------------------------------- campaigns
QUARTER = re.compile(r"^(\d{4})-Q([1-4])$")
DATE = re.compile(r"(\d{4}-\d{2}-\d{2})")
CUTOFF = {1: "03-01", 2: "06-01", 3: "09-01", 4: "12-01"}
PROVISIONAL = "provisional"


def campaign_of(dirname):
    """-> (campaign id, kind, sort key) of a directory name of results/, or None.

    results/<YYYY-Qn>/: a quarterly campaign; results/madrid-*: the GTFS-Madrid-Bench reference
    (kind "reference", never a campaign of GTFS France); any other directory with a date: the
    provisional runs made before the quarterly cycle, one campaign for all of them."""
    m = QUARTER.match(dirname)
    if m:
        y, q = int(m.group(1)), int(m.group(2))
        return dirname, "quarterly", "%d-%s" % (y, CUTOFF[q])
    m = DATE.search(dirname)
    if m and dirname.startswith("madrid-"):
        return "madrid", "reference", m.group(1)
    if m:
        return PROVISIONAL, "provisional", m.group(1)
    return None


def read_csv(path):
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _num(x):
    try:
        return float(x) if x not in (None, "") else None
    except ValueError:
        return None


def read_json(path):
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return json.load(f)


MACHINE_KEYS = ("cpu", "cpus", "ram_gb", "os", "kernel", "java", "python")


def machine_summary(entries):
    """The machine of a list of machine.json entries: the fields that do not name a host, a user
    or a path; and the limits seen."""
    if not entries:
        return None
    if isinstance(entries, dict):
        entries = [entries]
    out = {k: entries[0].get(k) for k in MACHINE_KEYS if entries[0].get(k) is not None}
    lim = []
    for e in entries:
        li = e.get("limits") or {}
        t = (li.get("memory"), li.get("time_s"), tuple(li.get("time_s_at") or ()))
        if t not in lim:
            lim.append(t)
    out["limits"] = [{"memory": m, "time_s": t, "time_s_at": list(a)} for m, t, a in lim]
    dates = sorted(e.get("date", "") for e in entries if e.get("date"))
    out["first"], out["last"] = (dates[0], dates[-1]) if dates else (None, None)
    return out


def discover(results_dir):
    """-> {campaign id: dict(id, kind, sort, dirs, record, machine, control)}"""
    camps = {}
    for d in sorted(glob.glob(os.path.join(results_dir, "*"))):
        if not os.path.isdir(d):
            continue
        name = os.path.basename(d)
        c = campaign_of(name)
        if c is None or not (os.path.exists(os.path.join(d, "perf.csv")) or os.path.exists(os.path.join(d, "carried.csv"))):
            continue
        cid, kind, key = c
        camp = camps.setdefault(cid, dict(id=cid, kind=kind, sort=key, dirs=[], record=None, machine=[],
                                          control=None))
        camp["dirs"].append(name)
        camp["sort"] = min(camp["sort"], key)
        camp.setdefault("dates", []).append(key)
        m = read_json(os.path.join(d, "machine.json"))
        if m:
            camp["machine"] += m if isinstance(m, list) else [m]
        if kind == "quarterly":
            camp["record"] = read_json(os.path.join(d, "campaign.json"))
            cp = os.path.join(d, "control", "perf.csv")
            if os.path.exists(cp):
                camp["control"] = read_csv(cp)
    for c in camps.values():
        c["machine"] = machine_summary(c["machine"])
    return camps


# ---------------------------------------------------------------------------------- the rows
def reference_counts(rows, scales, facts):
    """triples per (workload, scale): the reference engine (Morph-KGC) first, else the first engine
    that finished; expected: the counts known from the data (C6: one ex:points per shape, and
    rdf:first, rdf:rest per point; RML-CC lists have blank nodes, compared by count)."""
    triples, expected = {}, {}
    for r in rows:
        if r.get("status") == "ok" and r.get("triples"):
            k = (r["workload"], r["scale"])
            if k not in triples or r["engine"] == "morph-kgc":
                triples[k] = int(r["triples"])
    if facts:
        for sc in scales:
            fs = [facts.get("shapes", {}).get(f, {}) for f in sc["feeds"].split()]
            n = sum(x.get("shapes", 0) + 2 * x.get("points", 0) for x in fs)
            k = ("gtfs-france-%s-lists" % sc["series"], sc["scale"])
            expected[k] = n
            triples[k] = n
    return triples, expected


def correct(r, expected):
    """An output equal to the reference after normalisation (the adjudicated fingerprint, the
    expected count)."""
    ok = r["status"] == "ok" and r.get("equivalent") in ("yes", "reference", "")
    k = (r["workload"], r["scale"])
    if k in ADJUDICATED and r["status"] in ("ok", "wrong-output"):
        ok = r.get("digest") in ADJUDICATED[k]
    if k in expected and int(r.get("triples") or 0) != expected[k]:
        ok = False
    return ok


def symbol(r, expected):
    """The status symbol of a row of perf.csv (KeyError on a status that has no symbol)."""
    st, note = r.get("status", ""), r.get("note") or ""
    if any(x in r["workload"] for x in NOT_READ.get(r["engine"], ())):
        return "notread"
    if st in ("DNF", "OOM") and "smaller scale" in note:
        return "notrun"
    sym = RAW_STATUS[st]
    if sym in ("finished", "differs") and _num(r.get("wall_s")) is not None:
        return "finished" if correct(r, expected) else "differs"
    if sym in ("finished", "differs"):
        return "error"     # finished without a time: nothing to place
    return sym


def load(root=ROOT):
    """-> dict(campaigns=[...] latest last, rows=[...], versions=[...], engines=[...])"""
    results = os.path.join(root, "results")
    scales = read_csv(os.path.join(root, "snapshot", "scales.csv"))
    facts = read_json(os.path.join(root, "snapshot", "facts.json"))
    feeds_of = {(s["series"], s["scale"]): len(s["feeds"].split()) for s in scales}
    ADJUDICATED.clear()
    ADJUDICATED.update(read_references(results))
    camps = discover(results)
    reference = camps.pop("madrid", None)
    rel = releases()
    rows = []
    for cid, camp in camps.items():
        raw = []
        for name in camp["dirs"]:
            d = os.path.join(results, name)
            for fname, carried in (("perf.csv", False), ("carried.csv", True)):
                p = os.path.join(d, fname)
                if not os.path.exists(p):
                    continue
                for r in read_csv(p):
                    r = dict(r)
                    r["_measured_in"] = (r.get("measured_in") or cid) if carried else cid
                    r["_dir"] = name
                    raw.append(r)
        # one row per (workload, scale, engine, version): the latest
        latest = {}
        for r in raw:
            k = (r["workload"], r["scale"], r["engine"], r.get("version", ""))
            if k not in latest or (r.get("date") or "") >= (latest[k].get("date") or ""):
                latest[k] = r
        sel = list(latest.values())
        triples, expected = reference_counts(sel, scales, facts)
        for r in sel:
            ch, role, series = classify(r["workload"])
            limit = _num(r.get("time_limit_s"))
            sym = symbol(r, expected)
            wall = _num(r.get("wall_median_s")) or _num(r.get("wall_s"))
            t = wall if sym in ("finished", "differs") else (limit or 180.0) if sym == "timeout" else None
            n = triples.get((r["workload"], r["scale"]))
            single = series in ("cities",) and ch == "C4" and feeds_of.get((series, r["scale"])) == 1
            rows.append(dict(
                campaign=cid, measured_in=r["_measured_in"], carried=r["_measured_in"] != cid,
                date=(r.get("date") or "")[:19], workload=r["workload"], scale=r["scale"],
                engine=r["engine"], version=r.get("version", ""), vlabel=short_version(r["engine"], r.get("version", ""), rel),
                raw_status=r.get("status", ""), status=sym, t=t, limit=limit, rss=_num(r.get("rss_mb")),
                cap=r.get("mem_cap") or None, triples=int(r["triples"]) if r.get("triples") else None,
                n=n, runs=int(r["runs"]) if (r.get("runs") or "").isdigit() else None,
                translation_s=_num(r.get("translation_s")), challenge=ch, role=role, series=series,
                level=level_label(series, r["scale"]), lkey=list(level_key(series, r["scale"])),
                fig=not single, source=r["_dir"]))
        # cells of the engines that do not read a mapping, where the harness has no row
        have = {(r["workload"], r["scale"], r["engine"]) for r in rows if r["campaign"] == cid}
        tasks = sorted({(r["workload"], r["scale"]) for r in rows if r["campaign"] == cid})
        engs = {r["engine"] for r in rows if r["campaign"] == cid}
        for w, s in tasks:
            ch, role, series = classify(w)
            for e, pats in NOT_READ.items():
                if e in engs and (w, s, e) not in have and any(x in w for x in pats):
                    rows.append(dict(
                        campaign=cid, measured_in=cid, carried=False, date="", workload=w, scale=s, engine=e,
                        version="", vlabel="", raw_status="", status="notread", t=None, limit=None, rss=None,
                        cap=None, triples=None, n=triples.get((w, s)), runs=None, translation_s=None,
                        challenge=ch, role=role, series=series, level=level_label(series, s),
                        lkey=list(level_key(series, s)), fig=True, source=""))
    # our own engines: only the version measured last in each campaign
    last = {}
    for r in rows:
        if r["engine"] in OWN and r["version"]:
            k = (r["campaign"], r["engine"])
            last[k] = max(last.get(k, ("", "")), (r["date"], r["version"]))
    rows = [r for r in rows if not (r["engine"] in OWN and r["version"] and r["version"] != last[(r["campaign"], r["engine"])][1])]
    # versions: id, rank (measured last = highest) per (campaign, engine)
    vmap = {}
    for r in rows:
        if not r["version"]:
            continue
        k = (r["engine"], r["version"])
        v = vmap.setdefault(k, dict(engine=r["engine"], version=r["version"], label=r["vlabel"],
                                    patches=patches_of(r["version"]), campaigns=set(), last=""))
        v["campaigns"].add(r["campaign"])
        v["last"] = max(v["last"], r["date"])
    ids = {}
    for (e, ver), v in sorted(vmap.items(), key=lambda kv: (kv[1]["last"], kv[0])):
        base = "%s@%s" % (e, v["label"])
        vid, i = base, 2
        while vid in ids.values():
            vid, i = "%s#%d" % (base, i), i + 1
        ids[(e, ver)] = vid
        v["id"] = vid
    for r in rows:
        r["vid"] = ids.get((r["engine"], r["version"]), "")
    # a "not read" cell without a version takes the version of the engine with the most rows in
    # its campaign (the version measured on the whole plan)
    count = {}
    for r in rows:
        if r["vid"]:
            k = (r["campaign"], r["engine"], r["vid"], r["vlabel"])
            count[k] = count.get(k, 0) + 1
    best = {}
    for (c, e, vid, lab), n in count.items():
        if (c, e) not in best or (n, vid) > best[(c, e)][0]:
            best[(c, e)] = ((n, vid), vid, lab)
    for r in rows:
        if not r["vid"] and (r["campaign"], r["engine"]) in best:
            _, r["vid"], r["vlabel"] = best[(r["campaign"], r["engine"])]
    versions = sorted(vmap.values(), key=lambda v: (engine_order(v["engine"]), v["last"]))
    for v in versions:
        v["campaigns"] = sorted(v["campaigns"], key=lambda c: camps[c]["sort"])
    campaigns = sorted(camps.values(), key=lambda c: c["sort"])
    engines = sorted({r["engine"] for r in rows}, key=engine_order)
    rows.sort(key=lambda r: (camps[r["campaign"]]["sort"], challenge_order(r["challenge"]), r["workload"],
                             r["lkey"], engine_order(r["engine"]), r["date"]))
    # the Madrid fit of each campaign: its own runs of GTFS-Madrid-Bench (same machine and limits),
    # else the reference directories results/madrid-*
    fits_by = {}
    for c in campaigns:
        ref = madrid_reference(results, [c], reference)
        fits_by[c["id"]] = fits(madrid_rows(results, ref, rel)) if ref else {}
    reference = madrid_reference(results, campaigns, reference)
    madrid = madrid_rows(results, reference, rel) if reference else []
    return dict(campaigns=campaigns, rows=rows, versions=versions, engines=engines, scales=scales, facts=facts,
                madrid=madrid, fits=fits(madrid), fits_by=fits_by, reference=reference, population=population(root))


def madrid_reference(results, campaigns, fallback):
    """The runs of GTFS-Madrid-Bench that the Madrid fit uses: those of the latest quarterly
    campaign of `campaigns` that measured the workload gtfs (same machine and limits as its GTFS
    France runs), else the reference directories results/madrid-* (fallback)."""
    for c in reversed(campaigns):
        if c["kind"] != "quarterly":
            continue
        for name in c["dirs"]:
            p = os.path.join(results, name, "perf.csv")
            if os.path.exists(p) and any(r["workload"] == "gtfs" for r in read_csv(p)):
                return dict(fallback or {}, id=c["id"], kind="quarterly", dirs=list(c["dirs"]))
    return fallback


def engine_order(e):
    return (ENGINES.index(e), e) if e in ENGINES else (len(ENGINES), e)


def challenge_order(c):
    keys = [k for k, _ in CHALLENGES]
    return keys.index(c) if c in keys else len(keys)


def color(e, engines=()):
    if e in COLOR:
        return COLOR[e]
    extra = [x for x in engines if x not in COLOR]
    return EXTRA_COLORS[extra.index(e) % len(EXTRA_COLORS)] if e in extra else "#7f8c8d"


def default_view(rows, campaign):
    """The rows of the default view of a campaign: for each (workload, scale, engine), the row of
    the latest version of the engine (measured last in the campaign) that has one."""
    last = {}
    for r in rows:
        if r["campaign"] == campaign and r["date"]:
            k = (r["engine"], r["vid"])
            last[k] = max(last.get(k, ""), r["date"])
    best = {}
    for r in rows:
        if r["campaign"] != campaign:
            continue
        k = (r["workload"], r["scale"], r["engine"])
        rk = (last.get((r["engine"], r["vid"]), ""), r["vid"])
        if k not in best or rk > best[k][0]:
            best[k] = (rk, r)
    return [r for _, r in best.values()]


def latest_campaign(data):
    return data["campaigns"][-1]["id"] if data["campaigns"] else None


# ---------------------------------------------------------------------------------- Madrid fit
MADRID_TRIPLES = 395953    # distinct triples of GTFS-Madrid-Bench at scale 1 (official mapping)


def madrid_rows(results, reference, rel=None):
    """The rows of GTFS-Madrid-Bench (workload gtfs) of the reference directories (a quarterly
    campaign or results/madrid-*): the latest per (scale, engine), with the distinct triples of the
    scale."""
    latest = {}
    for name in reference["dirs"]:
        p = os.path.join(results, name, "perf.csv")
        if not os.path.exists(p):
            continue
        for r in read_csv(p):
            if r["workload"] != "gtfs":
                continue
            k = (r["scale"], r["engine"])
            if k not in latest or r.get("date", "") >= latest[k].get("date", ""):
                latest[k] = r
    out = []
    for (sc, e), r in sorted(latest.items(), key=lambda kv: (float(kv[0][0]), engine_order(kv[0][1]))):
        t = _num(r.get("wall_median_s")) or _num(r.get("wall_s"))
        out.append(dict(scale=sc, engine=e, version=r.get("version", ""), vlabel=short_version(e, r.get("version", ""), rel),
                        status=r.get("status"), t=t if r.get("status") == "ok" else None,
                        n=int(float(sc) * MADRID_TRIPLES), limit=_num(r.get("time_limit_s")), rss=_num(r.get("rss_mb"))))
    return out


def fit(points):
    """t = a + b n by least squares on the relative error over the finished runs: minimise
    sum(((a + b n_i) - t_i) / t_i)^2. None with fewer than two points."""
    pts = [(n, t) for n, t in points if t and t > 0]
    if len(pts) < 2:
        return None
    w = [1.0 / (t * t) for _, t in pts]
    s0 = sum(w)
    s1 = sum(wi * n for wi, (n, _) in zip(w, pts))
    s2 = sum(wi * n * n for wi, (n, _) in zip(w, pts))
    y0 = sum(wi * t for wi, (_, t) in zip(w, pts))
    y1 = sum(wi * n * t for wi, (n, t) in zip(w, pts))
    det = s0 * s2 - s1 * s1
    if det == 0:
        return None
    a = (y0 * s2 - y1 * s1) / det
    b = (s0 * y1 - s1 * y0) / det
    return (a, b, len(pts))


def fits(madrid):
    """{engine: (a, b, points)} of the engines with at least two finished Madrid runs."""
    out = {}
    for e in sorted({r["engine"] for r in madrid}):
        f = fit([(r["n"], r["t"]) for r in madrid if r["engine"] == e and r["status"] == "ok"])
        if f and f[1] > 0:
            out[e] = f
    return out


# ---------------------------------------------------------------------------------- population
def population(root=ROOT):
    """{feed: (population, source)} from snapshot/population.csv when it exists (optional):
    the population of the territory that the transport authority of the feed serves."""
    p = os.path.join(root, "snapshot", "population.csv")
    out = {}
    if os.path.exists(p):
        for r in read_csv(p):
            if r.get("population"):
                sirens = (r.get("sirens") or "").split()
                pops = [int(float(x)) for x in (r.get("populations") or "").split()]
                by_siren = dict(zip(sirens, pops)) if len(pops) == len(sirens) and sirens else {}
                out[r["feed"]] = (int(float(r["population"])), r.get("source", ""), by_siren)
    return out


def scale_population(pop, feeds):
    """The population of a scale, or None when a feed of it is unknown: each transport authority
    counted once, so that two feeds of one authority (a bus and a tram feed, a region and its
    aggregate) do not count its inhabitants twice; the sum over the feeds when a feed has no
    population per authority."""
    vals = [pop.get(f) for f in feeds]
    if not vals or any(v is None for v in vals):
        return None
    if all(len(v) > 2 and v[2] for v in vals):
        union = {}
        for v in vals:
            union.update(v[2])
        return sum(union.values())
    return sum(v[0] for v in vals)
