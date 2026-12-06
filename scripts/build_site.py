#!/usr/bin/env python3
"""Build the static results site of GTFS France into site/ (served by GitHub Pages).

    python3 scripts/build_site.py [--out DIR]

Python standard library and matplotlib only. Reads results/ (the campaigns, and the
GTFS-Madrid-Bench reference in results/madrid-*), snapshot/ (scales, stats, facts, and the
optional population.csv), maps/ (the static maps, and the layers of the interactive map in
maps/web/), CITATION.cff. Writes DIR (default site/), whose contents are replaced:

    index.html            what GTFS France is, how to cite it, how to submit an engine
    data.html             the scales, the maps (static and interactive), what the real feeds have
    results.html          the filterable table and the main figure (and the largest size finished)
    engines.html          the engines, their versions and patches, the machine, the campaigns
    campaigns/<id>.html   one page per campaign
    data/results.json, figures/, maps/, assets/

The output depends on the inputs only (no build date): a rebuild without new results leaves
site/ unchanged.
"""
import argparse
import html
import json
import os
import re
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import site_model as M  # noqa: E402

ROOT = M.ROOT
REPO_URL = "https://github.com/sparql-generate/gtfs-france"
ISSUE_FORM = REPO_URL + "/issues/new?template=engine-submission.yml"
DISPUTE_FORM = REPO_URL + "/issues/new?template=result-dispute.yml"
PAGES = [("index.html", "Overview"), ("data.html", "Data"), ("results.html", "Results"),
         ("engines.html", "Engines and campaigns")]
PROVISIONAL = ("<p class=\"notice\"><strong>Provisional numbers.</strong> These runs were made on a shared "
               "workstation with one run per configuration. The campaign of the dedicated server will replace them, "
               "so they should not be cited as final.</p>")
LEAFLET_SRI = {"leaflet.js": "sha256-20nQCchB9co0qIjJZRGuk2/Z9VM+kNiyxNV1lvTlZBo=",
               "leaflet.css": "sha256-p4NxAoJBhIIN+hmNHrzRCf9tD/miZyoHS5obTRR9BMY="}


def e(s):
    return html.escape("" if s is None else str(s), quote=True)


def num(x, d=0):
    if x is None:
        return ""
    return "{:,.{d}f}".format(x, d=d)


def page(title, body, current, depth=0, scripts=(), head=""):
    up = "../" * depth
    nav = "".join('<li><a href="%s%s"%s>%s</a></li>' % (up, href, ' aria-current="page"' if href == current else "", e(lab))
                  for href, lab in PAGES)
    js = "".join('<script src="%sassets/%s" defer></script>' % (up, s) for s in ("table.js",) + tuple(scripts))
    return ("<!doctype html>\n<html lang=\"en\">\n<head>\n<meta charset=\"utf-8\">\n"
            "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">\n"
            "<title>%s · GTFS France</title>\n<link rel=\"stylesheet\" href=\"%sassets/style.css\">\n%s%s\n</head>\n<body>\n"
            "<a class=\"skip\" href=\"#main\">Skip to the content</a>\n"
            "<header class=\"site\"><div class=\"wrap\"><a class=\"brand\" href=\"%sindex.html\">GTFS France</a>"
            "<nav aria-label=\"Site\"><ul>%s</ul></nav></div></header>\n"
            "<main id=\"main\" class=\"wrap\">\n%s\n</main>\n"
            "<footer><div class=\"wrap\">GTFS France is a benchmark of knowledge graph construction on the real feeds of "
            "<a href=\"https://transport.data.gouv.fr\">transport.data.gouv.fr</a>. Its code is under the Apache License 2.0, "
            "and its data are under the licences of their producers, which are set out in "
            "<a href=\"%s/blob/main/DATA-LICENCES.md\">DATA-LICENCES.md</a>. The site is built by <code>scripts/build_site.py</code> of <a href=\"%s\">the repository</a>.</div></footer>\n"
            "</body>\n</html>\n" % (e(title), up, head, js, up, nav, body, REPO_URL, REPO_URL))


def write(out, rel, text):
    p = os.path.join(out, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        f.write(text)


def th(cols):
    """Header cells of a sortable table: (label, numeric)."""
    return "".join('<th scope="col"%s><button type="button">%s</button></th>' % (' class="num"' if n else "", lab) for lab, n in cols)


# ---------------------------------------------------------------------------------- data
def snapshot_date():
    d = os.path.join(ROOT, "snapshot", "catalog")
    names = sorted(os.listdir(d)) if os.path.isdir(d) else []
    dates = [m.group(1) for n in names for m in [re.search(r"datasets-(\d{4}-\d{2}-\d{2})", n)] if m]
    return dates[-1] if dates else None


def citation():
    p = os.path.join(ROOT, "CITATION.cff")
    if not os.path.exists(p):
        return None
    text = open(p, encoding="utf-8").read()

    def g(k):
        m = re.search(r'^%s:\s*"?(.*?)"?\s*$' % k, text, re.M)
        return m.group(1) if m else ""
    fam = re.findall(r'family-names:\s*"?(.*?)"?\s*$', text, re.M)
    giv = re.findall(r'given-names:\s*"?(.*?)"?\s*$', text, re.M)
    authors = " and ".join("%s, %s" % (f, gv) for f, gv in zip(fam, giv))
    year = (g("date-released") or "")[:4]
    return ("@software{gtfs_france_%s,\n  author  = {%s},\n  title   = {%s},\n  version = {%s},\n  year    = {%s},\n"
            "  url     = {%s},\n  license = {%s}\n}" % (year, authors, g("title"), g("version"), year, g("repository-code"), g("license")))


def scales_table(data):
    stats = M.read_csv(os.path.join(ROOT, "snapshot", "stats.csv")) if os.path.exists(os.path.join(ROOT, "snapshot", "stats.csv")) else []
    per = {}
    for s in stats:
        d = per.setdefault(s["feed"], [0, 0])
        d[0] += int(s["rows"])
        d[1] += int(s["bytes"])
    tri = {}
    for r in data["rows"]:
        if r["role"] == "official" and r["challenge"] == "official" and r["n"]:
            tri[(r["series"], r["scale"])] = r["n"]
    facts = data.get("facts") or {}
    out = []
    for sc in data["scales"]:
        fs = sc["feeds"].split()
        n = tri.get((sc["series"], sc["scale"]))
        trips = sum((facts.get("stop_times") or {}).get(f, {}).get("trips", 0) for f in fs) if facts else None
        out.append(dict(series=sc["series"], scale=sc["scale"], name=sc["name"], label=sc["label"], feeds=len(fs),
                        rows=sum(per.get(f, [0, 0])[0] for f in fs), mb=sum(per.get(f, [0, 0])[1] for f in fs) / 1e6,
                        triples=n, madrid=n / M.MADRID_TRIPLES if n else None, trips=trips,
                        population=M.scale_population(data.get("population") or {}, fs), feed_ids=fs))
    out.sort(key=lambda x: M.level_key(x["series"], x["scale"]))
    return out


def export(data):
    """The data of results.html and data/results.json."""
    import site_figures as F
    camps = data["campaigns"]
    default = {id(r) for c in camps for r in M.default_view(data["rows"], c["id"])}
    levels, seen = [], set()
    for r in sorted(data["rows"], key=lambda r: r["lkey"]):
        lid = "%s@%s" % (r["series"], r["scale"])
        if lid not in seen:
            seen.add(lid)
            levels.append(dict(id=lid, label=r["level"]))
    rows = []
    for r in data["rows"]:
        x = {k: r[k] for k in ("campaign", "measured_in", "carried", "date", "workload", "scale", "engine", "version",
                               "vid", "vlabel", "status", "t", "limit", "rss", "cap", "triples", "n", "challenge", "role",
                               "series", "level", "lkey", "fig")}
        x["lid"] = "%s@%s" % (r["series"], r["scale"])
        x["latest"] = id(r) in default
        x["challenge_label"] = M.CHALLENGE_LABEL.get(r["challenge"], r["challenge"])
        x["chorder"] = M.challenge_order(r["challenge"])
        rows.append(x)
    engines = [dict(id=en, name=M.NAME.get(en, e(en)), text=M.TEXT_NAME.get(en, en), family=F.family(en),
                    color=M.color(en, data["engines"])) for en in data["engines"]]
    versions = [dict(id=v["id"], engine=v["engine"], label=v["label"], full=v["version"], last=v["last"],
                     campaigns=v["campaigns"]) for v in data["versions"]]
    return dict(latest=M.latest_campaign(data), campaigns=[dict(id=c["id"], kind=c["kind"], label=campaign_label(c)) for c in camps],
                engines=engines, versions=versions, challenges=[list(x) for x in M.CHALLENGES if x[0] != "madrid"],
                statuses=[list(s) for s in M.STATUSES], text_symbol=M.TEXT_SYMBOL, levels=levels,
                lanes=[list(x) for x in F.LANES], fits={c: {k: list(v) for k, v in f.items()} for c, f in data["fits_by"].items()}, rows=rows)


def campaign_label(c):
    if c["kind"] == "quarterly":
        return "%s (quarterly)" % c["id"]
    dates = sorted(c.get("dates") or [c["sort"]])
    span = dates[0] if dates[0] == dates[-1] else "%s to %s" % (dates[0], dates[-1])
    return "provisional runs, %s" % span


# ---------------------------------------------------------------------------------- figures
def figures(data, out):
    import site_figures as F
    made = {}
    for c in data["campaigns"]:
        rows = M.default_view(data["rows"], c["id"])
        d = os.path.join(out, "figures", c["id"])
        made[c["id"]] = dict(lanes=bool(F.lanes(rows, data["engines"], data["fits_by"][c["id"]], d)),
                             largest=bool(F.largest(rows, data["engines"], d)))
    made["feeds"] = bool(F.feeds(ROOT, os.path.join(out, "figures")))
    F.key(os.path.join(out, "figures"))
    return made


def fig_html(src_base, alt, caption, depth=0):
    up = "../" * depth
    return ('<figure><picture><source srcset="%s%s.svg" type="image/svg+xml"><img src="%s%s.png" alt="%s" loading="lazy">'
            '</picture><figcaption>%s</figcaption></figure>' % (up, src_base, up, src_base, e(alt), caption))


KEY_TEXT = ("A filled circle is a run that finished with the reference output, and a hollow circle a run whose output "
            "differs from it. A triangle marks a run over the time limit, drawn at the limit. A thick cross marks a run out "
            "of memory, the letter e an engine error, a dash a mapping that the engine does not read, and a small dot a run "
            "that was not made.")
LANES_CAP = ("Each lane holds the tasks of one challenge, with one row per engine in a fixed order. In the left part, the "
             "time of a run is divided by the time predicted by the engine's Madrid fit for the same number of triples, on a "
             "log scale where 1 means as predicted and the grey band a factor of two. The Madrid fit of an engine is the line "
             "t = a + b·n fitted on its finished runs of GTFS-Madrid-Bench, on the same machine "
             "and under the same limits, by least squares on the relative error. The engines with fewer than two finished "
             "Madrid runs have no fit, so their time is divided by the time limit in the middle part. The runs without a time "
             "are in the right part, one slot per task of the lane. Within a row, a thin line joins the runs of one workload "
             "in the order of their levels, and the points go down as the level grows. ")
LARGEST_CAP = ("For each series of tasks and each RML engine, the filled circle is the largest task that the engine finished "
               "and the cross the smallest task over a limit, so that the limit of the engine lies on the line between them. ")
FEEDS_CAP = ("For every scale, the upper part has the share of its input rows by table, its input rows, its feeds, the "
             "largest number of points of a shape, and the share of trips whose stop times are not in order. The lower part "
             "has the number of feeds of the catalogue that lack an optional file or have rows out of order. A copy of "
             "GTFS-Madrid-Bench has none of these variations. ")


# ---------------------------------------------------------------------------------- pages
def prov_notice(data, cid):
    """The notice of provisional numbers, when the campaign shown is the provisional one."""
    return PROVISIONAL if any(c["id"] == cid and c["kind"] == "provisional" for c in data["campaigns"]) else ""


def status_text(data):
    """The status of the results on the home page."""
    c = data["campaigns"][-1] if data["campaigns"] else None
    if c is None or c["kind"] == "provisional":
        return ("The results are provisional, because the runs were made on a shared workstation. A campaign on a "
                "dedicated server will replace them, and the benchmark will then be measured again every quarter.")
    return ("The results shown by default are those of campaign %s, measured on a dedicated server; the benchmark is "
            "measured again every quarter." % e(c["id"]))


def madrid_text(data):
    ref = data.get("reference") or {}
    if ref.get("kind") == "quarterly":
        scales = sorted({r["scale"] for r in data["madrid"]}, key=float)
        return ("These runs are those of campaign %s, at scales %s, on the same machine and under the same limits as its "
                "runs of GTFS France." % (e(ref["id"]), e(", ".join(scales))))
    return ("These runs were made at scales 1, 10 and 100 on the shared workstation of the provisional campaign, under its "
            "limits of 180 s and 12 GB, and they are kept in <code>results/madrid-*</code> as a reference that is not a "
            "campaign of GTFS France.")


def index_page(data):
    date = snapshot_date()
    bib = citation()
    body = """
<h1>GTFS France</h1>
<p>GTFS France is a benchmark of knowledge graph construction built from the real timetables that French transport
operators publish on the National Access Point, <a href="https://transport.data.gouv.fr">transport.data.gouv.fr</a>.
Its tables, columns and official RML mapping are those of
<a href="https://github.com/oeg-upm/gtfs-bench">GTFS-Madrid-Bench</a>, so that the two benchmarks can be compared. GTFS-Madrid-Bench
is made of copies of one feed of the Madrid metro, while GTFS France is made of hundreds of real feeds as they are
published, with their missing files, their rows out of order and their sizes from a few trips to the whole of
Île-de-France. Eight challenges, from C1 to C8, come from what these real feeds contain.</p>
<p class="notice">The data are a snapshot of the catalogue taken on %(date)s. %(status)s</p>
<p>The <a href="data.html">Data</a> page describes the scales of the benchmark, with maps of the networks they contain. The
<a href="results.html">Results</a> page lists every run of every engine, with filters and a figure that follows them. The
<a href="engines.html">Engines and campaigns</a> page has the versions measured, the machine and the limits.</p>
<h2 id="submit">Submitting an engine</h2>
<p>Authors who want their engine measured, or a new version of it, can open an issue with the
<a href="%(form)s">engine submission form</a>. The maintainer reviews the submission, writes an adapter in
<a href="https://github.com/sparql-generate/kgc-bench">kgc-bench</a> and measures the accepted engines in the campaign
that follows the next cut-off date, on 1 March, 1 June, 1 September or 1 December. Authors who ask for it see their
results in the issue two weeks before they are published. A status that looks wrong can be contested with the
<a href="%(dispute)s">result dispute form</a>, and <a href="%(repo)s/blob/main/MAINTENANCE.md">MAINTENANCE.md</a> holds
the rules of the cycle.</p>
<h2 id="cite">Citing GTFS France</h2>
<p>The repository has a <a href="%(repo)s/blob/main/CITATION.cff">CITATION.cff</a> file, and its BibTeX form follows.</p>
<pre>%(bib)s</pre>
""" % dict(date=e(date), status=status_text(data), form=ISSUE_FORM, dispute=DISPUTE_FORM, repo=REPO_URL, bib=e(bib or ""))
    return page("Overview", body, "index.html")


def data_page(data, made, networks):
    date = snapshot_date()
    rows = scales_table(data)
    trs = "".join(
        "<tr><td>%s</td><td class=\"num\">%s</td><td><code>%s</code><br><span class=\"small muted\">%s</span></td>"
        "<td class=\"num\">%s</td><td class=\"num\">%s</td><td class=\"num\">%s</td><td class=\"num\">%s</td>"
        "<td class=\"num\">%s</td><td class=\"num\">%s</td></tr>"
        % (e(M.SERIES_LABEL.get(r["series"], r["series"])), e(r["scale"]), e(r["name"]), e(r["label"]), num(r["feeds"]),
           num(r["rows"]), num(r["mb"], 1), num(r["triples"]) if r["triples"] else "–",
           ("×%s" % num(r["madrid"], 1 if r["madrid"] < 100 else 0)) if r["madrid"] else "–",
           num(r["population"]) if r["population"] else "n/a") for r in rows)
    maps = [("maps/scales-cities-coaches.png", "Map of metropolitan France with each city of the series in a magnifying circle, the rail core with its trains on the tracks and its coaches on the roads, and the regional aggregate of Auvergne-Rhône-Alpes.",
             "Each city of the series is drawn in a magnifying circle at its own scale, from the shapes of its feed. The trains of the rail core run on the tracks and its coaches on the roads of IGN ROUTE 500, and the regional aggregate of Auvergne-Rhône-Alpes is drawn in place."),
            ("maps/scales-territory.png", "Map of every stop of the whole territory and of the k series, with the overseas feeds in insets.",
             "The whole territory is drawn with every stop of its feeds, and the feeds of the k series by tier of size, with the overseas feeds in insets.")]
    maps_html = "".join('<figure class="maps"><a href="%s"><img src="%s" alt="%s" loading="lazy"></a><figcaption>%s</figcaption></figure>'
                        % (src, src, e(alt), e(cap)) for src, alt, cap in maps if os.path.exists(os.path.join(ROOT, src)))
    interactive = ""
    if networks.get("networks"):
        interactive = """
<h3>Interactive map</h3>
<p>On this map the networks of the cities, the rail core, its coaches and the feeds of k 10, k 50 and k 100 can be shown or
hidden. A click on a network brings up its level, feeds, trips, triples and inhabitants. Each feed of the k series is a
dot at the scale of the whole country and its lines appear when the map is zoomed in. From zoom level 13, a dot marks
every served stop, one per station, and a click on it brings up its name and the routes whose trips call there. The
lines are simplified, so that the map weighs a few megabytes, and the stops of a layer are fetched only when they are
shown. The background tiles come from OpenStreetMap.</p>
<div id="map" class="map js-only" role="region" aria-label="Interactive map of the networks of GTFS France"></div>
<noscript><p>The interactive map needs JavaScript; the static maps above hold the same networks.</p></noscript>
<script type="application/json" id="networks-data">%s</script>
""" % json.dumps(networks, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    body = """
<h1>Data</h1>
<p>The benchmark has three series of scales. The rail core has the national rail feeds, the cities series has eight levels
(seven cities from Bastia to Paris and the regional aggregate of Auvergne-Rhône-Alpes) and the whole territory, and the k series has the k smallest regional or urban feeds with shapes. The cities are
ordered by the number of triples of the official mapping, and every scale keeps a stable name. The snapshot of the
catalogue was taken on %(date)s.</p>
<h2 id="scales">The scales</h2>
<p>In the table, the rows and megabytes are those of the normalised tables of the scale, and the triples are the distinct
triples of the official mapping when a run of the reference engine finished. The Madrid-equivalent scale is the scale of
GTFS-Madrid-Bench with as many triples, at %(madrid)s triples per unit. The inhabitants are those of the territories of
the transport authorities that own the feeds, from the base of the transport authorities of Cerema on 1 January 2026,
and each authority is counted once in a scale. Only the feeds of transport authorities have inhabitants, so a scale with
a feed of the State or of a region, such as the national rail feeds of the rail core, reads n/a.</p>
<div class="table-wrap"><table class="sortable">
<thead><tr>%(th)s</tr></thead>
<tbody>%(trs)s</tbody></table></div>
<h2 id="maps">Maps</h2>
%(maps)s
%(interactive)s
<p class="small muted">The maps are produced works of the feeds of transport.data.gouv.fr, made available under the ODbL, the
Licence Ouverte or the Licence Mobilités, and of the other sources that the <a href="%(repo)s#maps">README</a> lists:
SNCF Réseau, Train Nomade after OpenStreetMap, IGN and Natural Earth. The inhabitants come from Cerema,
<a href="https://www.data.gouv.fr/datasets/liste-et-composition-des-autorites-organisatrices-de-la-mobilite-aom">Liste et
composition des autorités organisatrices de la mobilité</a>, edition of 1 January 2026, under the ODbL, and
<code>snapshot/population.csv</code>, which is derived from it, is under the ODbL too. The background of the interactive
map is © OpenStreetMap contributors.</p>
<h2 id="feeds">What the real feeds have</h2>
%(feeds)s
<h2 id="licences">Licences of the data</h2>
<p>The feeds keep the licences of their producers, which are the ODbL 1.0, the Licence Ouverte 1.0 and 2.0, and the
Licence Mobilités. The licence of each feed is in the manifest,
<a href="%(repo)s/blob/main/snapshot/manifest.csv">snapshot/manifest.csv</a>. The feeds under the Licence Mobilités are measured but never redistributed, and the conditions of
a redistribution are in <a href="%(repo)s/blob/main/DATA-LICENCES.md">DATA-LICENCES.md</a>.</p>
""" % dict(date=e(date), madrid=num(M.MADRID_TRIPLES), trs=trs, maps=maps_html, interactive=interactive, repo=REPO_URL,
           th=th([("Series", 0), ("Level", 1), ("Name", 0), ("Feeds", 1), ("Rows", 1), ("MB", 1), ("Triples", 1),
                  ("Madrid-equivalent", 1), ("Inhabitants", 1)]),
           feeds=fig_html("figures/real-feeds", "Input rows of every scale by table, and the variations of the schema of the feeds of the catalogue.",
                          FEEDS_CAP) if made.get("feeds") else "")
    head = ('<link rel="stylesheet" href="assets/leaflet/leaflet.css" integrity="%s">\n'
            '<script src="assets/leaflet/leaflet.js" integrity="%s" defer></script>' % (LEAFLET_SRI["leaflet.css"], LEAFLET_SRI["leaflet.js"])) if interactive else ""
    return page("Data", body, "data.html", scripts=("map.js",) if interactive else (), head=head)


RESULT_COLS = [("Campaign", 0), ("Challenge", 0), ("Workload", 0), ("Level", 0), ("Engine", 0), ("Version", 0), ("Status", 0),
               ("Time (s)", 1), ("Limit (s)", 1), ("Memory (MB)", 1), ("Triples", 1), ("Measured", 0)]


def table_rows(rows, data, campaign_col=True):
    out = []
    so = {s: i for i, (s, _, _) in enumerate(M.STATUSES)}
    for r in rows:
        meas = "measured %s, carried forward" % r["measured_in"] if r["carried"] else (r["date"] or "")[:10]
        cells = ["<td>%s</td>" % e(r["campaign"])] if campaign_col else []
        cells += ['<td data-v="%03d">%s</td>' % (M.challenge_order(r["challenge"]), e(M.CHALLENGE_LABEL.get(r["challenge"], r["challenge"]))),
                  "<td><code>%s</code></td>" % e(r["workload"]),
                  '<td data-v="%d%09d">%s</td>' % (r["lkey"][0], round(r["lkey"][1] * 10), e(r["level"])),
                  '<td data-v="%03d"><span class="dot" style="background:%s"></span>%s</td>' % (M.engine_order(r["engine"])[0], M.color(r["engine"], data["engines"]), M.NAME.get(r["engine"], e(r["engine"]))),
                  '<td title="%s">%s</td>' % (e(r["version"]), e(r["vlabel"])),
                  '<td data-v="%d"><span class="sym" aria-hidden="true">%s</span> %s</td>' % (so[r["status"]], M.TEXT_SYMBOL[r["status"]], M.STATUS_LABEL[r["status"]]),
                  '<td class="num">%s</td>' % num(r["t"], 2 if r["t"] is not None and r["t"] < 10 else 1),
                  '<td class="num">%s</td>' % num(r["limit"]), '<td class="num">%s</td>' % num(r["rss"]),
                  '<td class="num">%s</td>' % num(r["triples"]), "<td>%s</td>" % e(meas)]
        out.append("<tr%s>%s</tr>" % (' class="carried"' if r["carried"] else "", "".join(cells)))
    return "".join(out)


def sort_rows(rows):
    return sorted(rows, key=lambda r: (M.challenge_order(r["challenge"]), r["workload"], r["lkey"], M.engine_order(r["engine"])))


def results_page(data, made, payload):
    latest = M.latest_campaign(data)
    rows = sort_rows(M.default_view(data["rows"], latest))
    m = made.get(latest, {})
    static = fig_html("figures/%s/lanes" % latest, "Time of every run of the campaign, one lane per challenge and one row per engine.",
                      LANES_CAP) if m.get("lanes") else ""
    body = """
<h1>Results</h1>
%(prov)s
<p>This page lists every run of every engine on every workload and level. By default it lists the latest campaign and the
latest version of each engine. With the filters below, a reader can narrow the runs by challenge, engine, version, level,
status and campaign, and the selection is kept in the address of the page, so that a filtered view can be shared. The
figure and the table follow the filters.</p>
<section class="filters js-only" aria-labelledby="filters-title">
<h2 id="filters-title" style="margin-top:.5rem">Filters</h2>
<div id="facets" class="facets"></div>
<div class="bar"><label><input type="checkbox" id="all-versions"> Show every version of each engine</label>
<button type="button" class="reset" id="reset">Reset the filters</button>
<span id="count" class="count" role="status" aria-live="polite"></span></div>
</section>
<noscript><p class="notice">Without JavaScript, the page shows the latest campaign and a static figure, and the filters are not available.</p></noscript>
<h2 id="figure">Time of the runs by challenge</h2>
<ul id="lanes-legend" class="legend js-only" aria-label="Engines"></ul>
<div id="fig-lanes" class="lanes js-only" aria-describedby="cap-lanes"></div>
<p id="cap-lanes" class="small muted js-only">%(cap)s%(key)s</p>
<div class="nojs-only">%(static)s</div>
<h2 id="largest">Largest task finished</h2>
%(largest)s
<h2 id="table">Table</h2>
<p class="small">The time is the median wall time of the runs, or the limit for a run over the time limit. The memory is
the peak resident set, and the triples are the distinct triples of the output. A click on a column header sorts the
table. The full data are in <a href="data/results.json">data/results.json</a> and in the CSV files of
<a href="%(repo)s/tree/main/results">results/</a>.</p>
<div class="table-wrap"><table id="results-table" class="sortable"><caption class="skip">Runs</caption><thead><tr>%(th)s</tr></thead>
<tbody>%(trs)s</tbody></table></div>
<script type="application/json" id="results-data">%(json)s</script>
""" % dict(prov=prov_notice(data, latest), cap=LANES_CAP, key=KEY_TEXT, static=static, repo=REPO_URL, th=th(RESULT_COLS),
           trs=table_rows(rows, data),
           largest=fig_html("figures/%s/largest" % latest, "Largest task finished and smallest task over a limit, for each series and RML engine.",
                            LARGEST_CAP + "It covers the latest campaign and does not follow the filters.") if m.get("largest") else "",
           json=json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/"))
    return page("Results", body, "results.html", scripts=("results.js",))


def engines_page(data):
    cards = []
    for en in data["engines"]:
        vs = [v for v in data["versions"] if v["engine"] == en]
        rows = [r for r in data["rows"] if r["engine"] == en and r["date"]]
        items = []
        for v in vs:
            mine = [r for r in rows if r["vid"] == v["id"]]
            dates = sorted(r["date"] for r in mine)
            items.append("<tr><td>%s</td><td class=\"num\">%d</td><td>%s</td><td>%s</td></tr>"
                         % (e(v["label"]), len(mine), e(dates[-1][:10] if dates else ""), e(v["patches"]) if v["patches"] else
                            ("the patches of kgc-bench, tag patched-engines" if "patched" in v["version"] else "none")))
        cards.append('<section class="card"><h3><span class="dot" style="background:%s"></span>%s</h3>%s'
                     '<div class="table-wrap"><table class="sortable"><thead><tr>%s</tr></thead><tbody>%s</tbody></table></div></section>'
                     % (M.color(en, data["engines"]), M.NAME.get(en, e(en)),
                        "<p class=\"small muted\">%s</p>" % e(M.LONG[en]) if en in M.LONG else "",
                        th([("Version", 0), ("Runs", 1), ("Last run", 0), ("Patches applied", 0)]), "".join(items)))
    camps = []
    for c in reversed(data["campaigns"]):
        rows = [r for r in data["rows"] if r["campaign"] == c["id"] and r["date"]]
        carried = sum(r["carried"] for r in rows)
        rec = c.get("record") or {}
        mc = c.get("machine") or {}
        lim = "; ".join("%s, %s s" % (x.get("memory"), x.get("time_s")) for x in mc.get("limits", []))
        camps.append("<tr><td><a href=\"campaigns/%s.html\">%s</a></td><td>%s</td><td class=\"num\">%d</td><td class=\"num\">%d</td><td>%s</td><td>%s</td></tr>"
                     % (e(c["id"]), e(campaign_label(c)), e(rec.get("mode") or "provisional"), len(rows) - carried, carried,
                        e(lim), e("; ".join(rec.get("reasons") or [])) or "–"))
    machines = []
    for c in data["campaigns"]:
        mc = c.get("machine")
        if mc:
            machines.append("<tr><td>%s</td>%s</tr>" % (e(c["id"]), "".join("<td>%s</td>" % e(mc.get(k, "")) for k in ("cpu", "cpus", "ram_gb", "os", "java", "python"))))
    fits = "".join("<tr><td>%s</td><td class=\"num\">%s</td><td class=\"num\">%s</td><td class=\"num\">%d</td></tr>"
                   % (M.NAME.get(en, e(en)), num(a, 2), num(b * 1e6, 2), n) for en, (a, b, n) in sorted(data["fits"].items(), key=lambda kv: M.engine_order(kv[0])))
    nofit = [M.NAME.get(en, en) for en in M.RML_ENGINES if en in data["engines"] and en not in data["fits"]]
    body = """
<h1>Engines and campaigns</h1>
%(prov)s
<p>The RML engines run in the version that is most favourable to them. Where the released version does not read the
mapping or does not finish, the maintainers of the benchmark proposed patches to its authors, and the patched version is
the one measured. The patches live in <a href="https://github.com/sparql-generate/kgc-bench">kgc-bench</a> under the tag
<code>patched-engines-2026-11-28</code>. SPARQL-Generate and pysparql-generate are shown in their latest version only, and
a version that comes from a commit is named after its release tag.</p>
<div class="cards">%(cards)s</div>
<h2 id="campaigns">Campaigns</h2>
<p>A campaign is measured every quarter after the cut-off dates of 1 March, 1 June, 1 September and 1 December, and
its results go to <code>results/&lt;YYYY-Qn&gt;/</code>. When the machine, the data, the harness and the plan are unchanged,
only the new engines and versions are measured and the other rows are carried forward. Otherwise everything is measured
again, for the reasons listed in the table. The runs made before the quarterly cycle form one provisional campaign.</p>
<div class="table-wrap"><table class="sortable"><thead><tr>%(cth)s</tr></thead><tbody>%(camps)s</tbody></table></div>
<h2 id="machine">Machine</h2>
<p>The machine of each campaign comes from its <code>machine.json</code>, without host names and processes. A run over a
limit is not repeated at the larger scales of the same workload.</p>
<div class="table-wrap"><table class="sortable"><thead><tr>%(mth)s</tr></thead><tbody>%(machines)s</tbody></table></div>
<h2 id="madrid">The Madrid reference</h2>
<p>In the main figure of the results, every run is compared with the engine's own speed on GTFS-Madrid-Bench. %(madrid)s For each engine, the line
t = a + b·n is fitted by least squares on the relative error over its finished runs, where n is the number of distinct
triples. %(nofit)s</p>
<div class="table-wrap"><table class="sortable"><thead><tr>%(fth)s</tr></thead><tbody>%(fits)s</tbody></table></div>
""" % dict(prov=prov_notice(data, M.latest_campaign(data)), cards="".join(cards), madrid=madrid_text(data), camps="".join(camps), machines="".join(machines), fits=fits,
           cth=th([("Campaign", 0), ("Mode", 0), ("Rows measured", 1), ("Rows carried forward", 1), ("Limits", 0), ("Reasons for a full run", 0)]),
           mth=th([("Campaign", 0), ("CPU", 0), ("Cores", 1), ("RAM (GB)", 1), ("System", 0), ("Java", 0), ("Python", 0)]),
           fth=th([("Engine", 0), ("a (s)", 1), ("b (s per million triples)", 1), ("Madrid runs", 1)]),
           nofit=("%s finished fewer than two Madrid runs and have no fit." % " and ".join(nofit)) if nofit else "")
    return page("Engines and campaigns", body, "engines.html")


def campaign_page(data, c, made):
    cid = c["id"]
    rows = sort_rows(M.default_view(data["rows"], cid))
    rec = c.get("record") or {}
    m = made.get(cid, {})
    figs = fig_html("figures/%s/lanes" % cid, "Time of every run of campaign %s, one lane per challenge." % cid, LANES_CAP, depth=1) if m.get("lanes") else ""
    ctl = ""
    if c.get("control"):
        ctl = ("<h2>Control set</h2><div class=\"table-wrap\"><table class=\"sortable\"><thead><tr>%s</tr></thead><tbody>%s</tbody></table></div>"
               % (th([("Engine", 0), ("Workload", 0), ("Scale", 1), ("Status", 0), ("Median (s)", 1)]), "".join(
                   "<tr><td>%s</td><td><code>%s</code></td><td class=\"num\">%s</td><td>%s</td><td class=\"num\">%s</td></tr>"
                   % (e(r["engine"]), e(r["workload"]), e(r["scale"]), e(r["status"]), e(r.get("wall_median_s") or r.get("wall_s"))) for r in c["control"])))
        if (rec.get("control") or {}).get("reasons"):
            ctl += "<p>The control set drifted: %s.</p>" % e("; ".join(rec["control"]["reasons"]))
    body = """
<h1>Campaign %(label)s</h1>
%(prov)s
<p>The results of this campaign are in %(dirs)s.%(mode)s The table holds the latest version of each engine, and the
<a href="../results.html#camp=%(id)s">results page</a> can filter the same runs.</p>
%(figs)s
%(ctl)s
<h2>Table</h2>
<div class="table-wrap"><table class="sortable"><thead><tr>%(th)s</tr></thead><tbody>%(trs)s</tbody></table></div>
""" % dict(id=e(cid), label=e(campaign_label(c)), prov=PROVISIONAL if c["kind"] == "provisional" else "", dirs=e(", ".join("results/%s/" % d for d in c["dirs"])),
           mode=(" It was a %s campaign%s." % (e(rec.get("mode")), (", for these reasons: " + e("; ".join(rec["reasons"]))) if rec.get("reasons") else "")) if rec else "",
           figs=figs, ctl=ctl, th=th(RESULT_COLS[1:]), trs=table_rows(rows, data, campaign_col=False))
    return page("Campaign %s" % cid, body, "engines.html", depth=1)


# ---------------------------------------------------------------------------------- the map
def networks(data):
    """The networks of the interactive map: one per city of the cities series with a layer in
    maps/web/, and the rail core; their numbers for the popups."""
    web = os.path.join(ROOT, "maps", "web")
    if not os.path.isdir(web):
        return {}
    rows = {(r["series"], r["scale"]): r for r in scales_table(data)}
    out = dict(snapshot=snapshot_date(), networks=[])
    for (series, scale), r in sorted(rows.items(), key=lambda kv: M.level_key(*kv[0])):
        f = "cities-%s.geojson" % scale
        info = dict(series=M.SERIES_LABEL.get(series, series), level=scale, name=r["name"], label=r["label"],
                    level_label=M.level_label(series, scale), city=M.SHORT_CITY.get(int(scale), r["label"]) if series == "cities" else r["label"],
                    feeds=r["feeds"], trips=r["trips"], triples=r["triples"], population=r["population"])
        if series == "cities" and os.path.exists(os.path.join(web, f)):
            out["networks"].append(dict(info, layer="maps/web/" + f, stops=stops_file("stops-cities-%s.json" % scale)))
        if series == "rail":
            if os.path.exists(os.path.join(web, "rail.geojson")):
                out["rail"] = dict(info, layer="maps/web/rail.geojson", stops=stops_file("stops-rail.json"))
            if os.path.exists(os.path.join(web, "coach.geojson")):
                out["coach"] = dict(info, layer="maps/web/coach.geojson")
    out["k"] = []
    lo = 0
    for tier, color in K_TIERS:
        f = "k-%d.geojson" % tier
        if os.path.exists(os.path.join(web, f)):
            r = rows.get(("k", str(tier)), {})
            out["k"].append(dict(tier=tier, first=lo + 1, color=color, layer="maps/web/" + f,
                                 stops=stops_file("stops-k-%d.json" % tier), triples=r.get("triples"),
                                 name=r.get("name")))
        lo = tier
    return out


K_TIERS = [(10, "#7a1f1f"), (50, "#d9682f"), (100, "#c99a1e")]   # the tiers of the k series on the maps


def stops_file(name):
    return "maps/web/" + name if os.path.exists(os.path.join(ROOT, "maps", "web", name)) else None


# ---------------------------------------------------------------------------------- build
def build(out, root=None):
    global ROOT
    saved, ROOT = ROOT, root or ROOT
    try:
        return _build(out)
    finally:
        ROOT = saved


def _build(out):
    data = M.load(ROOT)
    if os.path.isdir(out) and os.listdir(out):
        if not os.path.exists(os.path.join(out, ".nojekyll")):
            sys.exit("%s is not empty and was not written by build_site.py (no .nojekyll): not replaced" % out)
        shutil.rmtree(out)
    os.makedirs(os.path.join(out, "assets"), exist_ok=True)
    made = figures(data, out)
    payload = export(data)
    write(out, "data/results.json", json.dumps(payload, ensure_ascii=False, indent=1) + "\n")
    for name in ("style.css", "results.js", "table.js", "map.js"):
        shutil.copy(os.path.join(HERE, "site_assets", name), os.path.join(out, "assets", name))
    shutil.copytree(os.path.join(HERE, "site_assets", "leaflet"), os.path.join(out, "assets", "leaflet"))
    os.makedirs(os.path.join(out, "maps"), exist_ok=True)
    mdir = os.path.join(ROOT, "maps")
    for f in sorted(os.listdir(mdir)) if os.path.isdir(mdir) else []:
        if f.endswith(".png"):
            shutil.copy(os.path.join(mdir, f), os.path.join(out, "maps", f))
    if os.path.isdir(os.path.join(mdir, "web")):
        shutil.copytree(os.path.join(mdir, "web"), os.path.join(out, "maps", "web"))
    write(out, "index.html", index_page(data))
    write(out, "data.html", data_page(data, made, networks(data)))
    write(out, "results.html", results_page(data, made, payload))
    write(out, "engines.html", engines_page(data))
    for c in data["campaigns"]:
        write(out, "campaigns/%s.html" % c["id"], campaign_page(data, c, made))
    write(out, ".nojekyll", "")
    return data


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", default=os.path.join(ROOT, "site"), help="the output directory (default site/)")
    a = ap.parse_args(argv)
    data = build(a.out)
    print("site written to %s: %d campaigns, %d rows" % (a.out, len(data["campaigns"]), len(data["rows"])))


if __name__ == "__main__":
    main()
