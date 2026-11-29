#!/usr/bin/env python3
"""Build the static results site of GTFS France into site/ (served by GitHub Pages).

    python3 scripts/build_site.py [--out DIR]

Python standard library and matplotlib only. Reads results/ (campaigns), snapshot/ (scales,
stats, facts), maps/*.png, CITATION.cff; writes DIR (default site/), whose contents are
replaced: index.html, results.html, engines.html, campaigns.html, campaigns/<id>.html,
submit.html, data/results.json, figures/, maps/, assets/. The output depends on the inputs only
(no build date), so that a rebuild without a new result leaves site/ unchanged.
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
# distinct triples of GTFS-Madrid-Bench at scale 1 with its official mapping, as measured by
# kgc-bench (the triples of a scale N are N times this number)
MADRID_TRIPLES = 395953
PAGES = [("index.html", "Overview"), ("results.html", "Results"), ("engines.html", "Engines"),
         ("campaigns.html", "Campaigns"), ("submit.html", "Submit an engine")]
PROVISIONAL = ("<p class=\"notice\"><strong>Provisional numbers.</strong> The runs listed here were made on a "
               "shared workstation, one run per configuration; the campaign of the dedicated server replaces "
               "them. Do not cite them as final.</p>")


def e(s):
    return html.escape("" if s is None else str(s), quote=True)


def num(x, d=0):
    if x is None:
        return ""
    return "{:,.{d}f}".format(x, d=d)


def page(title, body, current, depth=0, scripts=()):
    up = "../" * depth
    nav = "".join('<li><a href="%s%s"%s>%s</a></li>' % (up, href, ' aria-current="page"' if href == current else "", e(lab))
                  for href, lab in PAGES)
    js = "".join('<script src="%sassets/%s" defer></script>' % (up, s) for s in scripts)
    return ("<!doctype html>\n<html lang=\"en\">\n<head>\n<meta charset=\"utf-8\">\n"
            "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">\n"
            "<title>%s · GTFS France</title>\n<link rel=\"stylesheet\" href=\"%sassets/style.css\">\n%s\n</head>\n<body>\n"
            "<a class=\"skip\" href=\"#main\">Skip to the content</a>\n"
            "<header class=\"site\"><div class=\"wrap\"><a class=\"brand\" href=\"%sindex.html\">GTFS France</a>"
            "<nav aria-label=\"Site\"><ul>%s</ul></nav></div></header>\n"
            "<main id=\"main\" class=\"wrap\">\n%s\n</main>\n"
            "<footer><div class=\"wrap\">GTFS France, a knowledge graph construction benchmark on the real feeds of "
            "<a href=\"https://transport.data.gouv.fr\">transport.data.gouv.fr</a>. Code: Apache-2.0. Data: the licences of "
            "their producers (<a href=\"%s/blob/main/DATA-LICENCES.md\">DATA-LICENCES.md</a>). Source of this site: "
            "<a href=\"%s\">the repository</a>, <code>scripts/build_site.py</code>.</div></footer>\n</body>\n</html>\n"
            % (e(title), up, js, up, nav, body, REPO_URL, REPO_URL))


def write(out, rel, text):
    p = os.path.join(out, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        f.write(text)


# ---------------------------------------------------------------------------------- data
def snapshot_date():
    names = sorted(os.listdir(os.path.join(ROOT, "snapshot", "catalog"))) if os.path.isdir(os.path.join(ROOT, "snapshot", "catalog")) else []
    dates = [m.group(1) for n in names for m in [re.search(r"datasets-(\d{4}-\d{2}-\d{2})", n)] if m]
    return dates[-1] if dates else None


def citation():
    p = os.path.join(ROOT, "CITATION.cff")
    if not os.path.exists(p):
        return None, None
    text = open(p, encoding="utf-8").read()

    def g(k):
        m = re.search(r'^%s:\s*"?(.*?)"?\s*$' % k, text, re.M)
        return m.group(1) if m else ""
    fam = re.findall(r'family-names:\s*"?(.*?)"?\s*$', text, re.M)
    giv = re.findall(r'given-names:\s*"?(.*?)"?\s*$', text, re.M)
    authors = " and ".join("%s, %s" % (f, gv) for f, gv in zip(fam, giv))
    year = (g("date-released") or "")[:4]
    bib = ("@software{gtfs_france_%s,\n  author  = {%s},\n  title   = {%s},\n  version = {%s},\n  year    = {%s},\n"
           "  url     = {%s},\n  license = {%s}\n}" % (year, authors, g("title"), g("version"), year, g("repository-code"), g("license")))
    return text, bib


def scales_table(data):
    stats = M.read_csv(os.path.join(ROOT, "snapshot", "stats.csv"))
    per = {}
    for s in stats:
        d = per.setdefault(s["feed"], [0, 0])
        d[0] += int(s["rows"])
        d[1] += int(s["bytes"])
    tri = {}
    for r in data["rows"]:      # the reference count of the official workload, latest campaign last
        if r["role"] == "official" and r["challenge"] == "official" and r["n"]:
            tri[(r["series"], r["scale"])] = r["n"]
    out = []
    for sc in data["scales"]:
        fs = sc["feeds"].split()
        rows = sum(per.get(f, [0, 0])[0] for f in fs)
        mb = sum(per.get(f, [0, 0])[1] for f in fs) / 1e6
        n = tri.get((sc["series"], sc["scale"]))
        out.append(dict(series=sc["series"], scale=sc["scale"], name=sc["name"], label=sc["label"], feeds=len(fs),
                        rows=rows, mb=mb, triples=n, madrid=n / MADRID_TRIPLES if n else None))
    out.sort(key=lambda x: M.level_key(x["series"], x["scale"]))
    return out


def export(data):
    """The data of results.html and data/results.json."""
    camps = data["campaigns"]
    latest = M.latest_campaign(data)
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
        rows.append(x)
    engines = [dict(id=en, name=M.NAME.get(en, e(en)), text=M.TEXT_NAME.get(en, en),
                    svg=M.NAME.get(en, e(en)).replace("<sup>t</sup>", '<tspan baseline-shift="super" font-size="8">t</tspan>'),
                    color=M.color(en, data["engines"])) for en in data["engines"]]
    versions = [dict(id=v["id"], engine=v["engine"], label=v["label"], full=v["version"], last=v["last"],
                     campaigns=v["campaigns"]) for v in data["versions"]]
    from site_figures import LANES
    return dict(latest=latest, campaigns=[dict(id=c["id"], kind=c["kind"], label=campaign_label(c)) for c in camps],
                engines=engines, versions=versions, challenges=[list(x) for x in M.CHALLENGES],
                statuses=[list(s) for s in M.STATUSES], text_symbol=M.TEXT_SYMBOL, levels=levels,
                lanes=[list(x) for x in LANES], rows=rows)


def campaign_label(c):
    return "%s (%s)" % (c["id"], "quarterly" if c["kind"] == "quarterly" else "provisional runs")


# ---------------------------------------------------------------------------------- figures
def figures(data, out):
    import site_figures as F
    made = {}
    for c in data["campaigns"]:
        rows = M.default_view(data["rows"], c["id"])
        d = os.path.join(out, "figures", c["id"])
        made[c["id"]] = {k: bool(f(rows, data["engines"], d)) for k, f in
                         (("panels", F.panels), ("lanes", F.lanes), ("largest", F.largest))}
    made["feeds"] = bool(F.feeds(ROOT, os.path.join(out, "figures")))
    F.key(os.path.join(out, "figures"))
    return made


def fig_html(src_base, alt, caption, depth=0, cls=""):
    up = "../" * depth
    return ('<figure%s><picture><source srcset="%s%s.svg" type="image/svg+xml"><img src="%s%s.png" alt="%s" loading="lazy">'
            '</picture><figcaption>%s</figcaption></figure>' % (' class="%s"' % cls if cls else "", up, src_base, up, src_base, e(alt), caption))


KEY_TEXT = ("Symbols: filled circle, finished with the reference output; hollow circle, output differs from the reference "
            "output; right-pointing triangle, over the time limit (drawn at the limit); thick cross, out of memory; "
            "letter e, engine error; dash, mapping not read; small dot, not run. Engines in a fixed order: Morph-KGC, FlexRML, "
            "SDM-RDFizer, BURP, RMLMapper, SG<sup>t</sup>, pySG<sup>t</sup>, then the engines of the hand-written queries of C1 to C3.")
PANELS_CAP = ("One panel per engine: time against the distinct triples of the task (log axes). Colour: the challenge "
              "(blue: official mapping and controls; orange: C4; green: C6; violet: C7; dark green: C1 to C3; grey: the others). "
              "Dashed lines: the time limits, over the sizes where each applied. Top strip: out of memory and engine error, at "
              "the size of the task; bottom strip: mapping not read and not run. A second version of an engine has another "
              "marker shape. ")
LANES_CAP = ("One lane per challenge, one sub-row per engine and version, in the fixed order. Left: seconds (log scale; "
             "dashed lines: the time limits). Right: the runs without a time, one slot per task of the lane. GTFS-Madrid-Bench "
             "reference times are not part of the results of this repository, so the times are not divided by a Madrid fit "
             "as in the paper. ")
LARGEST_CAP = ("For each series of tasks and each RML engine: the largest task finished (filled; hollow when its output "
               "differs) and the smallest task over a limit (cross), with a line between the two, where the limit lies. ")
FEEDS_CAP = ("Top: for every scale, the share of its input rows by table, the input rows, the feeds, the largest number of "
             "points of a shape and the share of trips whose stop times are not in order. Bottom: how many of the feeds of "
             "the catalogue lack an optional file or have rows out of order (a copy of GTFS-Madrid-Bench has none of these). ")


# ---------------------------------------------------------------------------------- pages
def index_page(data):
    date = snapshot_date()
    latest = M.latest_campaign(data)
    rows = scales_table(data)
    trs = "".join(
        "<tr><td>%s</td><td class=\"num\">%s</td><td><code>%s</code><br><span class=\"small muted\">%s</span></td>"
        "<td class=\"num\">%s</td><td class=\"num\">%s</td><td class=\"num\">%s</td><td class=\"num\">%s</td><td class=\"num\">%s</td></tr>"
        % (e(M.SERIES_LABEL.get(r["series"], r["series"])), e(r["scale"]), e(r["name"]), e(r["label"]), num(r["feeds"]),
           num(r["rows"]), num(r["mb"], 1), num(r["triples"]) if r["triples"] else "–",
           "×%s" % num(r["madrid"], 1 if r["madrid"] < 100 else 0) if r["madrid"] else "–") for r in rows)
    cff, bib = citation()
    maps = [("maps/scales-cities.png", "Map of metropolitan France with the cities series: each city in a magnifying circle at its own scale, the rail core and the regional aggregate of Auvergne-Rhône-Alpes.",
             "The cities series (levels 1 to 8 and 10), each city in a magnifying circle at its own scale, drawn from the shapes of its feed; the rail core (3) on the tracks, and the regional aggregate of Auvergne-Rhône-Alpes (9)."),
            ("maps/scales-cities-coaches.png", "The same map, with the coaches of the rail core drawn on the roads.",
             "The same map with the coaches of the rail core, routed on the roads of ROUTE 500 (IGN)."),
            ("maps/scales-territory.png", "Map of every stop of the whole territory and of the k series, with the overseas feeds in insets.",
             "The whole territory (11), every stop of its feeds, and the k series by tier of size; the overseas feeds in insets.")]
    maps_html = "".join('<figure class="maps"><a href="%s"><img src="%s" alt="%s" loading="lazy"></a><figcaption>%s</figcaption></figure>'
                        % (src, src, e(alt), e(cap)) for src, alt, cap in maps if os.path.exists(os.path.join(ROOT, src)))
    body = """
<h1>GTFS France: real transport feeds for knowledge graph construction</h1>
<p>GTFS France is a benchmark of knowledge graph construction built from the real GTFS feeds of the French National Access
Point for transport data, <a href="https://transport.data.gouv.fr">transport.data.gouv.fr</a>. Its tables, columns and
official RML mapping are those of <a href="https://github.com/oeg-upm/gtfs-bench">GTFS-Madrid-Bench</a>, so that the two can
be compared; its data are hundreds of real feeds as published, in place of N copies of one feed, with ten challenges (C1 to
C10) that the real feeds raise.</p>
<p class="notice"><strong>Status: provisional.</strong> Snapshot of the catalogue of %(date)s. The results come from runs on a
shared workstation (campaign %(latest)s); the campaign of the dedicated server will replace them, then one campaign each
quarter.</p>
<ul>
<li><a href="results.html">Results</a>: every engine on every workload and level, with filters, a sortable table and figures.</li>
<li><a href="engines.html">Engines</a>: the versions measured, the patches applied, the machine and the limits.</li>
<li><a href="campaigns.html">Campaigns</a>: the history, one page per campaign.</li>
<li><a href="submit.html">Submit an engine</a> or a new version of an engine.</li>
</ul>
<h2 id="scales">The scales</h2>
<p>Three series: the rail core, ten cities and the whole territory (levels ordered by the triples of the official mapping),
and the k smallest regional or urban feeds with shapes. Rows and megabytes: the normalised tables of the scale. Triples:
distinct triples of the official mapping (reference engine), when a run finished. Madrid-equivalent: the scale of
GTFS-Madrid-Bench with as many triples (%(madrid)s triples per unit).</p>
<div class="table-wrap"><table>
<thead><tr><th>Series</th><th class="num">Level</th><th>Name</th><th class="num">Feeds</th><th class="num">Rows</th><th class="num">MB</th><th class="num">Triples</th><th class="num">Madrid-equivalent</th></tr></thead>
<tbody>%(trs)s</tbody></table></div>
<h2 id="maps">Maps</h2>
%(maps)s
<p class="small muted">The maps are produced works of the feeds of transport.data.gouv.fr (snapshot of %(date)s) under the ODbL, the
Licence Ouverte or the Licence Mobilités, and of the other sources listed in the
<a href="%(repo)s#maps">README</a> (SNCF Réseau, Train Nomade after OpenStreetMap, IGN, Natural Earth).</p>
<h2 id="licences">Licences of the data</h2>
<p>The code is under the Apache License 2.0. The feeds keep the licences of their producers (ODbL 1.0, Licence Ouverte 1.0 and
2.0, Licence Mobilités), given per feed by <a href="%(repo)s/blob/main/snapshot/manifest.csv">snapshot/manifest.csv</a>; the
feeds under the Licence Mobilités are measured and never redistributed. The measurements are produced works of the feeds;
the conditions are in <a href="%(repo)s/blob/main/DATA-LICENCES.md">DATA-LICENCES.md</a>.</p>
<h2 id="cite">How to cite</h2>
<p>The repository has a <a href="%(repo)s/blob/main/CITATION.cff">CITATION.cff</a>; in BibTeX:</p>
<pre>%(bib)s</pre>
<h2 id="submit">Submit an engine</h2>
<p>Engine authors ask for a new engine or a new version through the <a href="%(form)s">engine submission form</a>; the
maintainer measures the accepted submissions in the campaign of the next quarter. <a href="submit.html">How it works</a>.</p>
""" % dict(date=e(date), latest=e(latest), madrid=num(MADRID_TRIPLES), trs=trs, maps=maps_html, repo=REPO_URL,
           bib=e(bib or ""), form=ISSUE_FORM)
    return page("Overview", body, "index.html")


def table_html(rows, data, campaign_col=True):
    head = [("campaign", "Campaign", "")] if campaign_col else []
    head += [("challenge", "Challenge", ""), ("workload", "Workload", ""), ("level", "Level", ""), ("engine", "Engine", ""),
             ("vlabel", "Version", ""), ("status", "Status", ""), ("t", "Time (s)", "num"), ("limit", "Limit (s)", "num"),
             ("rss", "Memory (MB)", "num"), ("triples", "Triples", "num"), ("measured", "Measured", "")]
    th = "".join('<th scope="col" data-key="%s"%s><button type="button">%s</button></th>' % (k, ' class="num"' if c else "", lab)
                 for k, lab, c in head)
    trs = []
    for r in rows:
        meas = "measured %s, carried forward" % r["measured_in"] if r["carried"] else (r["date"] or "")[:10]
        cells = ["<td>%s</td>" % e(r["campaign"])] if campaign_col else []
        cells += ["<td>%s</td>" % e(M.CHALLENGE_LABEL.get(r["challenge"], r["challenge"])), "<td><code>%s</code></td>" % e(r["workload"]),
                  "<td>%s</td>" % e(r["level"]),
                  '<td><span class="dot" style="background:%s"></span>%s</td>' % (M.color(r["engine"], data["engines"]), M.NAME.get(r["engine"], e(r["engine"]))),
                  '<td title="%s">%s</td>' % (e(r["version"]), e(r["vlabel"])),
                  '<td><span class="sym" aria-hidden="true">%s</span> %s</td>' % (M.TEXT_SYMBOL[r["status"]], M.STATUS_LABEL[r["status"]]),
                  '<td class="num">%s</td>' % num(r["t"], 2 if r["t"] is not None and r["t"] < 10 else 1),
                  '<td class="num">%s</td>' % num(r["limit"]), '<td class="num">%s</td>' % num(r["rss"]),
                  '<td class="num">%s</td>' % num(r["triples"]), "<td>%s</td>" % e(meas)]
        trs.append("<tr%s>%s</tr>" % (' class="carried"' if r["carried"] else "", "".join(cells)))
    return ('<div class="table-wrap"><table id="results-table"><caption class="skip">Results</caption><thead><tr>%s</tr></thead>'
            '<tbody>%s</tbody></table></div>' % (th, "".join(trs)))


def results_page(data, made, payload):
    latest = M.latest_campaign(data)
    rows = M.default_view(data["rows"], latest)
    rows.sort(key=lambda r: (M.challenge_order(r["challenge"]), r["workload"], r["lkey"], M.engine_order(r["engine"])))
    m = made.get(latest, {})
    static = ""
    if m.get("panels"):
        static += fig_html("figures/%s/panels" % latest, "Panels by engine: time against distinct triples, campaign %s." % latest,
                           PANELS_CAP + "Campaign %s, latest version of each engine." % e(latest))
    if m.get("lanes"):
        static += fig_html("figures/%s/lanes" % latest, "Lanes by challenge: time of every engine, campaign %s." % latest,
                           LANES_CAP + "Campaign %s, latest version of each engine." % e(latest))
    body = """
<h1>Results</h1>
%(prov)s
<p>Every run of every engine on every workload and level. By default, the page lists the latest campaign
(%(latest)s) and, for each engine, its latest version. With the filters below, a reader selects challenges, engines,
versions, levels, statuses and campaigns; the selection is kept in the address of the page, so that a filtered view can be
shared.
The table and the two figures below follow the filters. A row measured in an earlier campaign and carried forward
(the measurement context did not change) is marked as such in the column <em>Measured</em>.</p>
<p class="small">%(key)s</p>
<figure><img src="figures/status-key.png" alt="Key of the status symbols: finished, output differs, over time limit, out of memory, engine error, mapping not read, not run." style="max-width:100%%;border:0"></figure>
<section class="filters js-only" aria-labelledby="filters-title">
<h2 id="filters-title" style="margin-top:.5rem">Filters</h2>
<div id="facets" class="facets"></div>
<div class="bar"><label><input type="checkbox" id="all-versions"> show every version of each engine (side by side)</label>
<button type="button" class="reset" id="reset">Reset the filters</button>
<span id="count" class="count" role="status" aria-live="polite"></span></div>
</section>
<noscript><p class="notice">Without JavaScript, the page lists the default view and the static figures; the filters need JavaScript.</p></noscript>
<h2 id="figures">Figures</h2>
<h3>Time by engine</h3>
<div id="fig-panels" class="panels js-only" aria-describedby="cap-panels"></div>
<p id="cap-panels" class="small muted js-only">%(pcap)s</p>
<h3>Time by challenge</h3>
<div id="fig-lanes" class="lanes js-only" aria-describedby="cap-lanes"></div>
<p id="cap-lanes" class="small muted js-only">%(lcap)s</p>
<div class="nojs-only">%(static)s</div>
<p class="small js-only">Static renders of the default view (SVG, PNG): <a href="figures/%(latest)s/panels.svg">panels by engine</a>,
<a href="figures/%(latest)s/lanes.svg">lanes by challenge</a>.</p>
<h3>Largest size finished</h3>
%(largest)s
<h3>What the real feeds have</h3>
%(feeds)s
<h2 id="table">Table</h2>
<p class="small">Time: the median wall time of the runs (at the limit for a run over the time limit). Memory: peak resident
set. Triples: distinct triples of the output. Click a column header to sort. The full data:
<a href="data/results.json">data/results.json</a>, and the CSV files of <a href="%(repo)s/tree/main/results">results/</a>.</p>
%(table)s
<script type="application/json" id="results-data">%(json)s</script>
""" % dict(prov=PROVISIONAL, latest=e(latest), key=KEY_TEXT, pcap=PANELS_CAP, lcap=LANES_CAP, static=static,
           largest=fig_html("figures/%s/largest" % latest, "Largest task finished and smallest task over a limit, per series and engine.",
                            LARGEST_CAP) if m.get("largest") else "<p>No series with a size.</p>",
           feeds=fig_html("figures/real-feeds", "Input rows of every scale by table, and the schema variations of the feeds of the catalogue.",
                          FEEDS_CAP) if made.get("feeds") else "",
           repo=REPO_URL, table=table_html(rows, data), json=json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/"))
    return page("Results", body, "results.html", scripts=("results.js",))


def engines_page(data):
    cards = []
    for en in data["engines"]:
        vs = [v for v in data["versions"] if v["engine"] == en]
        rows = [r for r in data["rows"] if r["engine"] == en and r["date"]]
        lims = sorted({(r["limit"], r["cap"]) for r in rows if r["limit"] or r["cap"]}, key=lambda x: (x[0] or 0, x[1] or ""))
        items = []
        for v in vs:
            mine = [r for r in rows if r["vid"] == v["id"]]
            dates = sorted(r["date"] for r in mine)
            items.append("<li><strong>%s</strong> <span class=\"muted small\">(%d runs; %s; campaigns %s)</span>%s<br>"
                         "<code class=\"small\">%s</code></li>"
                         % (e(v["label"]), len(mine), e("%s to %s" % (dates[0][:16].replace("T", " "), dates[-1][:16].replace("T", " ")) if dates else ""),
                            e(", ".join(v["campaigns"])),
                            "<br><span class=\"small\">Patches proposed to its authors, applied: %s</span>" % e(v["patches"]) if v["patches"] else
                            ("<br><span class=\"small\">Built with the patches proposed to its authors (kgc-bench, tag patched-engines).</span>" if "patched" in v["version"] else ""),
                            e(v["version"])))
        cards.append('<section class="card"><h3><span class="dot" style="background:%s"></span>%s</h3>%s<ul>%s</ul>'
                     '<p class="small">Limits seen: %s.</p></section>'
                     % (M.color(en, data["engines"]), M.NAME.get(en, e(en)),
                        "<p class=\"small muted\">%s</p>" % e(M.LONG[en]) if en in M.LONG else "", "".join(items),
                        e("; ".join("%s s, %s" % (num(a), b or "?") for a, b in lims)) or "none recorded"))
    machines = []
    for c in data["campaigns"]:
        mc = c.get("machine")
        if not mc:
            continue
        lim = "; ".join("memory %s, time %s s%s" % (x.get("memory"), x.get("time_s"), (" (" + ", ".join(map(str, x["time_s_at"])) + ")") if x.get("time_s_at") else "")
                        for x in mc.get("limits", []))
        machines.append('<section class="card"><h3>Campaign %s</h3><dl class="kv">%s<dt>limits</dt><dd>%s</dd><dt>runs</dt><dd>%s to %s</dd></dl></section>'
                        % (e(c["id"]), "".join("<dt>%s</dt><dd>%s</dd>" % (e(k), e(mc[k])) for k in M.MACHINE_KEYS if k in mc),
                           e(lim), e((mc.get("first") or "")[:16].replace("T", " ")), e((mc.get("last") or "")[:16].replace("T", " "))))
    body = """
<h1>Engines</h1>
%s
<p>The engines measured and their versions. The RML engines run in the version most favourable to them: with the patches
that the maintainers of the benchmark proposed to their authors, where the released version does not read the mapping or
does not finish (the patches live in <a href="https://github.com/sparql-generate/kgc-bench">kgc-bench</a>, tag
<code>patched-engines-2026-11-28</code>). The version strings are those recorded by the harness; the patch subjects may be cut.</p>
<div class="cards">%s</div>
<h2 id="machine">Machine and limits</h2>
<p>From the <code>machine.json</code> of each campaign (host names and processes left out). Each run has a memory limit and
a time limit; a run over a limit is not tried again at the larger scales of the same workload (first-failure rule).</p>
<div class="cards">%s</div>
""" % (PROVISIONAL, "".join(cards), "".join(machines) or "<p>No machine record.</p>")
    return page("Engines", body, "engines.html")


def campaigns_page(data):
    items = []
    for c in reversed(data["campaigns"]):
        rows = [r for r in data["rows"] if r["campaign"] == c["id"] and r["date"]]
        carried = sum(r["carried"] for r in rows)
        rec = c.get("record") or {}
        mode = rec.get("mode") or ("provisional runs" if c["kind"] == "provisional" else "")
        items.append("<tr><td><a href=\"campaigns/%s.html\">%s</a>%s</td><td>%s</td><td class=\"num\">%d</td><td class=\"num\">%d</td><td>%s</td></tr>"
                     % (e(c["id"]), e(c["id"]), " (latest)" if c["id"] == M.latest_campaign(data) else "", e(mode),
                        len(rows) - carried, carried, e("; ".join(rec.get("reasons") or [])) or "–"))
    body = """
<h1>Campaigns</h1>
%s
<p>One campaign each quarter, after the cut-off dates of 1 March, 1 June, 1 September and 1 December, in
<code>results/&lt;YYYY-Qn&gt;/</code>; the runs before the quarterly cycle are grouped by their date. When the measurement
context (machine, data snapshot, harness, campaign plan) is unchanged, a campaign measures only the new engines and versions
and carries the other rows forward; otherwise it measures everything, for the reasons listed. The rules are in
<a href="%s/blob/main/MAINTENANCE.md">MAINTENANCE.md</a>.</p>
<div class="table-wrap"><table><thead><tr><th>Campaign</th><th>Mode</th><th class="num">Rows measured</th><th class="num">Rows carried forward</th><th>Reasons for a full run</th></tr></thead>
<tbody>%s</tbody></table></div>
""" % (PROVISIONAL, REPO_URL, "".join(items))
    return page("Campaigns", body, "campaigns.html")


def campaign_page(data, c, made):
    cid = c["id"]
    rows = M.default_view(data["rows"], cid)
    allrows = [r for r in data["rows"] if r["campaign"] == cid]
    rows.sort(key=lambda r: (M.challenge_order(r["challenge"]), r["workload"], r["lkey"], M.engine_order(r["engine"])))
    rec = c.get("record") or {}
    m = made.get(cid, {})
    figs = ""
    if m.get("panels"):
        figs += fig_html("figures/%s/panels" % cid, "Panels by engine, campaign %s." % cid, PANELS_CAP, depth=1)
    if m.get("lanes"):
        figs += fig_html("figures/%s/lanes" % cid, "Lanes by challenge, campaign %s." % cid, LANES_CAP, depth=1)
    if m.get("largest"):
        figs += fig_html("figures/%s/largest" % cid, "Largest size finished, campaign %s." % cid, LARGEST_CAP, depth=1)
    ctl = ""
    if c.get("control"):
        ctl = "<h2>Control set</h2><div class=\"table-wrap\"><table><thead><tr><th>Engine</th><th>Workload</th><th class=\"num\">Scale</th><th>Status</th><th class=\"num\">Median (s)</th></tr></thead><tbody>%s</tbody></table></div>" % "".join(
            "<tr><td>%s</td><td><code>%s</code></td><td class=\"num\">%s</td><td>%s</td><td class=\"num\">%s</td></tr>"
            % (e(r["engine"]), e(r["workload"]), e(r["scale"]), e(r["status"]), e(r.get("wall_median_s") or r.get("wall_s"))) for r in c["control"])
        if (rec.get("control") or {}).get("reasons"):
            ctl += "<p>Drift found: %s.</p>" % e("; ".join(rec["control"]["reasons"]))
    body = """
<h1>Campaign %(id)s</h1>
%(prov)s
<dl class="kv"><dt>kind</dt><dd>%(kind)s</dd><dt>result directories</dt><dd>%(dirs)s</dd>%(mode)s<dt>rows</dt><dd>%(n)d (default view: %(nd)d)</dd></dl>
<p><a href="../results.html#camp=%(id)s">Filter these results</a> on the results page.</p>
%(figs)s
%(ctl)s
<h2>Table (latest version of each engine)</h2>
%(table)s
""" % dict(id=e(cid), prov=PROVISIONAL, kind=e(campaign_label(c)), dirs=e(", ".join("results/%s/" % d for d in c["dirs"])),
           mode=("<dt>mode</dt><dd>%s</dd><dt>reasons</dt><dd>%s</dd>" % (e(rec.get("mode")), e("; ".join(rec.get("reasons") or [])) or "–")) if rec else "",
           n=len(allrows), nd=len(rows), figs=figs, ctl=ctl, table=table_html(rows, data, campaign_col=False))
    return page("Campaign %s" % cid, body, "campaigns.html", depth=1, scripts=("table.js",))


def submit_page():
    body = """
<h1>Submit an engine</h1>
<p>GTFS France is measured again every quarter. Engine authors can ask for a new engine, or a new version of an engine
already measured, to be included.</p>
<ol>
<li>Open an issue with the <a href="%(form)s">engine submission form</a>: the engine, an immutable version (tag, release or
commit), its licence, how to build or install it with pinned dependencies, its command line, the RML modules it reads, a
contact, and whether you want to see the results before they are published.</li>
<li>The maintainer reviews it and writes an engine adapter and a version pin in
<a href="https://github.com/sparql-generate/kgc-bench">kgc-bench</a> (a pull request with the adapter is welcome), then labels the
issue <code>accepted</code>. The commands of an issue are never run as written.</li>
<li>The submissions accepted before a cut-off date (1 March, 1 June, 1 September, 1 December) are measured in the campaign of that quarter, on the dedicated server under the same rules for every engine: the same memory and time limits, the
first-failure rule, the fingerprint of the outputs against the reference output.</li>
<li>Authors who asked for it receive their results in the issue before publication, and can answer for two weeks. Then the
maintainer publishes the results here and closes the issue.</li>
</ol>
<p>To contest a published status (for instance an output reported as different that you consider equivalent), use the
<a href="%(dispute)s">result dispute form</a>.</p>
<p>The whole cycle, what is automated and what the maintainer does by hand, is described in
<a href="%(repo)s/blob/main/MAINTENANCE.md">MAINTENANCE.md</a>; how to contribute in
<a href="%(repo)s/blob/main/CONTRIBUTING.md">CONTRIBUTING.md</a>.</p>
""" % dict(form=ISSUE_FORM, dispute=DISPUTE_FORM, repo=REPO_URL)
    return page("Submit an engine", body, "submit.html")


TABLE_JS = """/* Sortable tables of the campaign pages (no framework). */
(function () {
  "use strict";
  document.documentElement.classList.add("js");
  document.querySelectorAll("table#results-table").forEach(function (t) {
    t.querySelectorAll("th[data-key] button").forEach(function (b, i) {
      b.addEventListener("click", function () {
        var th = b.parentNode, asc = th.getAttribute("aria-sort") !== "ascending";
        t.querySelectorAll("th").forEach(function (o) { o.removeAttribute("aria-sort"); });
        th.setAttribute("aria-sort", asc ? "ascending" : "descending");
        var tb = t.tBodies[0], rows = Array.prototype.slice.call(tb.rows), num = th.classList.contains("num");
        rows.sort(function (a, c) {
          var x = a.cells[i].textContent.trim(), y = c.cells[i].textContent.trim();
          if (num) { x = x === "" ? Infinity : parseFloat(x.replace(/,/g, "")); y = y === "" ? Infinity : parseFloat(y.replace(/,/g, "")); }
          return (x < y ? -1 : x > y ? 1 : 0) * (asc ? 1 : -1);
        });
        rows.forEach(function (r) { tb.appendChild(r); });
      });
    });
  });
})();
"""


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
    for name in ("style.css", "results.js"):
        shutil.copy(os.path.join(HERE, "site_assets", name), os.path.join(out, "assets", name))
    write(out, "assets/table.js", TABLE_JS)
    os.makedirs(os.path.join(out, "maps"), exist_ok=True)
    for f in sorted(os.listdir(os.path.join(ROOT, "maps"))) if os.path.isdir(os.path.join(ROOT, "maps")) else []:
        if f.endswith(".png"):
            shutil.copy(os.path.join(ROOT, "maps", f), os.path.join(out, "maps", f))
    write(out, "index.html", index_page(data))
    write(out, "results.html", results_page(data, made, payload))
    write(out, "engines.html", engines_page(data))
    write(out, "campaigns.html", campaigns_page(data))
    for c in data["campaigns"]:
        write(out, "campaigns/%s.html" % c["id"], campaign_page(data, c, made))
    write(out, "submit.html", submit_page())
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
