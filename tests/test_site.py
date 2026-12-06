"""The results site (scripts/build_site.py, scripts/site_model.py, scripts/site_figures.py): built
on the results of the repository into a temporary directory, and on a fixture with two versions
of one engine."""
import csv
import glob
import json
import os
import re
import shutil
import sys

import pytest

pytest.importorskip("matplotlib")

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import build_site as B  # noqa: E402
import site_model as M  # noqa: E402

PAGES = ["index.html", "data.html", "results.html", "engines.html", "data/results.json", "assets/style.css",
         "assets/results.js", "assets/table.js", "assets/map.js", "assets/leaflet/leaflet.js", "assets/leaflet/leaflet.css"]
FIELDS = ["workload", "scale", "engine", "version", "status", "viable", "runs", "wall_s", "wall_median_s", "rss_mb",
          "mem_cap", "triples", "equivalent", "note", "date", "campaign", "digest", "time_limit_s"]


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    out = str(tmp_path_factory.mktemp("site") / "site")
    data = B.build(out, root=ROOT)
    return out, data


def test_pages_exist(built):
    out, data = built
    for p in PAGES:
        assert os.path.exists(os.path.join(out, p)), p
    for c in data["campaigns"]:
        assert os.path.exists(os.path.join(out, "campaigns", c["id"] + ".html"))


def test_every_referenced_file_exists(built):
    out, _ = built
    for page in glob.glob(os.path.join(out, "**", "*.html"), recursive=True):
        text = open(page, encoding="utf-8").read()
        for ref in re.findall(r'(?:src|srcset|href)="([^"#?]+)"', text):
            if re.match(r"^[a-z]+:", ref) or ref.startswith("//"):
                continue
            target = os.path.normpath(os.path.join(os.path.dirname(page), ref))
            assert os.path.exists(target), "%s: %s" % (os.path.relpath(page, out), ref)


def test_figures(built):
    """One main figure (lanes by challenge) and the largest size; no panel per engine."""
    out, data = built
    latest = M.latest_campaign(data)
    for name in ("lanes", "largest"):
        for ext in ("svg", "png"):
            assert os.path.exists(os.path.join(out, "figures", latest, "%s.%s" % (name, ext)))
    assert not glob.glob(os.path.join(out, "figures", "*", "panels.*"))
    text = open(os.path.join(out, "results.html"), encoding="utf-8").read()
    assert "figures/%s/lanes.svg" % latest in text and "panels" not in text and "real-feeds" not in text
    assert "figures/real-feeds.svg" in open(os.path.join(out, "data.html"), encoding="utf-8").read()


def test_every_table_is_sortable(built):
    out, _ = built
    for page in glob.glob(os.path.join(out, "**", "*.html"), recursive=True):
        text = open(page, encoding="utf-8").read()
        tables = re.findall(r"<table[^>]*>", text)
        assert all('class="sortable"' in t for t in tables), page
        for head in re.findall(r"<thead><tr>(.*?)</tr></thead>", text, re.S):
            assert head.count("<th") == head.count("<button"), page
        if tables:
            assert "assets/table.js" in text, page


def test_versions_by_release_name(built):
    _, data = built
    labels = {v["engine"]: [] for v in data["versions"]}
    for v in data["versions"]:
        labels[v["engine"]].append(v["label"])
    assert labels["pysparql-generate-translated"] == ["0.4.4 + rml2sg 0.5.4"]
    assert labels["sg-java-translated"] == ["2.6.4 + rml2sg 0.5.4"]
    assert labels["pysparql-generate"] == ["0.4.4"] and labels["sg-java"] == ["2.6.4"]
    assert not any(re.search(r"\b[0-9a-f]{10}\b", lab) for v in labels.values() for lab in v if "development" not in lab)
    # our own engines: one version per campaign, nothing older in the rows
    for e in M.OWN:
        assert len({r["version"] for r in data["rows"] if r["engine"] == e and r["version"]}) <= 1


def test_madrid_reference_is_not_a_campaign(built):
    _, data = built
    assert all(c["kind"] != "reference" and not c["id"].startswith("madrid") for c in data["campaigns"])
    assert {"sg-java-translated", "pysparql-generate-translated", "morph-kgc", "flexrml", "sdm-rdfizer"} <= set(data["fits"])
    assert "burp" not in data["fits"]
    a, b, n = data["fits"]["flexrml"]
    assert n == 3 and b > 0


def test_fit_on_relative_error():
    a, b, n = M.fit([(1e5, 2.0), (1e6, 11.0), (1e7, 101.0)])
    assert n == 3 and abs(b * 1e6 - 10.0) < 0.5 and abs(a - 1.0) < 0.5
    assert M.fit([(1e5, 2.0)]) is None


def test_map_layers_within_budget():
    web = os.path.join(ROOT, "maps", "web")
    files = glob.glob(os.path.join(web, "*.geojson"))
    assert files, "maps/web/ has no layer"
    assert sum(os.path.getsize(f) for f in files) <= 4_000_000
    for f in files:
        d = json.load(open(f, encoding="utf-8"))
        assert d["type"] == "FeatureCollection" and d["features"]
    stops = glob.glob(os.path.join(web, "stops-*.json"))
    assert sum(os.path.getsize(f) for f in stops) <= 8_000_000
    for f in stops:
        d = json.load(open(f, encoding="utf-8"))
        assert d["stops"] and all(0 <= s[4] < len(d["feeds"]) and all(0 <= i < len(d["routes"]) for i in s[3])
                                  for s in d["stops"])


def test_leaflet_integrity(built):
    import base64
    import hashlib
    out, _ = built
    text = open(os.path.join(out, "data.html"), encoding="utf-8").read()
    for name, sri in B.LEAFLET_SRI.items():
        raw = open(os.path.join(out, "assets", "leaflet", name), "rb").read()
        assert sri == "sha256-" + base64.b64encode(hashlib.sha256(raw).digest()).decode()
        assert 'integrity="%s"' % sri in text
    assert "tile.openstreetmap.org" in open(os.path.join(out, "assets", "map.js"), encoding="utf-8").read()
    assert "OpenStreetMap</a> contributors" in open(os.path.join(out, "assets", "map.js"), encoding="utf-8").read()


def test_every_status_has_a_symbol():
    known = {s for s, _, _ in M.STATUSES}
    for p in glob.glob(os.path.join(ROOT, "results", "*", "perf.csv")):
        for r in M.read_csv(p):
            assert r["status"] in M.RAW_STATUS, (p, r["status"])
            sym = M.symbol(r, {})
            assert sym in known and sym in M.TEXT_SYMBOL


def test_results_json(built):
    out, data = built
    d = json.load(open(os.path.join(out, "data", "results.json"), encoding="utf-8"))
    assert d["latest"] == M.latest_campaign(data)
    assert {r["status"] for r in d["rows"]} <= {s[0] for s in d["statuses"]}
    assert {r["vid"] for r in d["rows"]} <= {v["id"] for v in d["versions"]}
    assert {r["engine"] for r in d["rows"]} == {e["id"] for e in d["engines"]}
    embedded = open(os.path.join(out, "results.html"), encoding="utf-8").read()
    assert 'id="results-data"' in embedded
    # one row per (campaign, workload, scale, engine) in the default view
    keys = [(r["campaign"], r["workload"], r["scale"], r["engine"]) for r in d["rows"] if r["latest"]]
    assert len(keys) == len(set(keys))


def test_provisional_on_results_pages(built):
    out, data = built
    for p in ["results.html", "engines.html"] + ["campaigns/%s.html" % c["id"] for c in data["campaigns"]]:
        assert "Provisional numbers" in open(os.path.join(out, p), encoding="utf-8").read(), p


def test_rebuild_is_identical(built, tmp_path):
    out, _ = built
    out2 = str(tmp_path / "again")
    B.build(out2, root=ROOT)
    for p in ("results.html", "index.html", "data/results.json"):
        assert open(os.path.join(out, p), encoding="utf-8").read() == open(os.path.join(out2, p), encoding="utf-8").read(), p


def test_classify():
    assert M.classify("gtfs-france-cities") == ("official", "official", "cities")
    assert M.classify("gtfs-france-k-feeds") == ("C4", "challenge", "k")
    assert M.classify("gtfs-france-cities-shapes0") == ("official", "control", "cities")
    assert M.classify("gtfs-france-catalog") == ("C7", "challenge", "catalog")
    assert M.classify("gtfs-france-cities-fn-subject") == ("C8", "challenge", "cities")
    assert M.classify("gtfs-france-cities-raw") == ("C8", "challenge", "cities")
    assert M.classify("gtfs-france-cities-shapes") == ("shapes", "candidate", "cities")
    assert M.classify("gtfs-france-cities-trip-bounds") == ("C2", "challenge", "cities")
    assert M.classify("gtfs") == ("madrid", "official", "madrid")


# ---------------------------------------------------------------------------------- fixtures
def fixture_root(tmp_path, campaigns):
    """A repository with the snapshot of this one and the given results: {dir: (perf rows, carried rows)}."""
    root = tmp_path / "repo"
    (root / "snapshot").mkdir(parents=True)
    for f in ("scales.csv", "stats.csv", "facts.json"):
        shutil.copy(os.path.join(ROOT, "snapshot", f), root / "snapshot" / f)
    for name, (perf, carried) in campaigns.items():
        d = root / "results" / name
        d.mkdir(parents=True)
        for fname, rows, extra in (("perf.csv", perf, []), ("carried.csv", carried, ["measured_in"])):
            if rows is None:
                continue
            with open(d / fname, "w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=FIELDS + extra)
                w.writeheader()
                for r in rows:
                    w.writerow({k: r.get(k, "") for k in FIELDS + extra})
    return str(root)


def row(w, s, e, v, t, date, status="ok", **kw):
    return dict(dict(workload=w, scale=s, engine=e, version=v, status=status, wall_s=t, wall_median_s=t, rss_mb="900",
                     mem_cap="24G", triples="1000", equivalent="reference" if e == "morph-kgc" else "yes", date=date,
                     time_limit_s="600"), **kw)


def test_two_versions_of_one_engine(tmp_path):
    root = fixture_root(tmp_path, {"2027-Q1": ([
        row("gtfs-france-cities", "1", "morph-kgc", "2.10.0", "5.0", "2027-03-02T10:00:00"),
        row("gtfs-france-cities", "2", "morph-kgc", "2.10.0", "8.0", "2027-03-02T10:05:00"),
        row("gtfs-france-cities", "1", "morph-kgc", "2.11.0", "4.0", "2027-03-03T10:00:00"),
        row("gtfs-france-cities", "1", "flexrml", "3.1.0", "1.0", "2027-03-02T11:00:00"),
    ], None)})
    data = M.load(root)
    morph = [v for v in data["versions"] if v["engine"] == "morph-kgc"]
    assert [v["label"] for v in morph] == ["2.10.0", "2.11.0"]
    view = M.default_view(data["rows"], "2027-Q1")
    got = {(r["scale"], r["engine"]): r["vlabel"] for r in view}
    # the latest version where it has a row, the earlier one elsewhere
    assert got == {("1", "morph-kgc"): "2.11.0", ("2", "morph-kgc"): "2.10.0", ("1", "flexrml"): "3.1.0"}
    out = str(tmp_path / "site")
    B.build(out, root=root)
    d = json.load(open(os.path.join(out, "data", "results.json"), encoding="utf-8"))
    rows = [r for r in d["rows"] if r["engine"] == "morph-kgc"]
    assert len(rows) == 3 and sum(r["latest"] for r in rows) == 2
    assert {r["vid"] for r in rows} == {"morph-kgc@2.10.0", "morph-kgc@2.11.0"}


def test_carried_rows_keep_their_campaign(tmp_path):
    root = fixture_root(tmp_path, {
        "2026-Q4": ([row("gtfs-france-cities", "1", "morph-kgc", "2.10.0", "5.0", "2026-12-02T10:00:00")], None),
        "2027-Q1": ([row("gtfs-france-cities", "1", "flexrml", "3.2.0", "1.0", "2027-03-02T10:00:00")],
                    [dict(row("gtfs-france-cities", "1", "morph-kgc", "2.10.0", "5.0", "2026-12-02T10:00:00"), measured_in="2026-Q4")])})
    data = M.load(root)
    assert [c["id"] for c in data["campaigns"]] == ["2026-Q4", "2027-Q1"]
    q1 = {r["engine"]: r for r in M.default_view(data["rows"], "2027-Q1")}
    assert q1["morph-kgc"]["carried"] and q1["morph-kgc"]["measured_in"] == "2026-Q4"
    assert not q1["flexrml"]["carried"] and q1["flexrml"]["measured_in"] == "2027-Q1"
    out = str(tmp_path / "site")
    B.build(out, root=root)
    assert "measured 2026-Q4, carried forward" in open(os.path.join(out, "campaigns", "2027-Q1.html"), encoding="utf-8").read()


def test_campaign_of():
    assert M.campaign_of("2027-Q1") == ("2027-Q1", "quarterly", "2027-03-01")
    assert M.campaign_of("validation-2026-11-28-v1") == ("provisional", "provisional", "2026-11-28")
    assert M.campaign_of("madrid-2026-11-29") == ("madrid", "reference", "2026-11-29")
    assert M.campaign_of("tmp") is None
    assert M.campaign_of("gtfs-france-2026-11-28")[2] < M.campaign_of("2026-Q4")[2]


def test_short_version():
    rel = M.releases()
    assert M.short_version("pysparql-generate-translated", "pysparql-generate 53e856329b + rml2sparql-generate d81cdee", rel) == "0.4.4 + rml2sg 0.5.4"
    assert M.short_version("sg-java-translated", "2.6.4 (release) + rml2sparql-generate d81cdee", rel) == "2.6.4 + rml2sg 0.5.4"
    assert M.short_version("pysparql-generate", "pysparql-generate 0123456789", rel) == "0123456789"   # no tag: the commit
    assert M.short_version("sdm-rdfizer", "4.7 [patches: Add a base_iri option, Fix join conditions]", rel) == "4.7 + 2 patches"
    assert M.short_version("morph-kgc", "2.10.0 [patches: main 979ade7, Read RML-IO (x, Accept y]", rel) == "2.10.0 + 2 patches"


def test_own_engines_latest_version_only(tmp_path):
    root = fixture_root(tmp_path, {"gtfs-france-2026-11-28": ([
        row("gtfs-france-cities", "1", "sg-java-translated", "2.6.3 (release) + rml2sparql-generate 634b2fa", "5.0", "2026-11-28T10:00:00"),
        row("gtfs-france-cities", "2", "sg-java-translated", "2.6.3 (release) + rml2sparql-generate 634b2fa", "6.0", "2026-11-28T10:01:00"),
        row("gtfs-france-cities", "1", "sg-java-translated", "2.6.4 (release) + rml2sparql-generate d81cdee", "4.0", "2026-11-29T10:00:00"),
        row("gtfs-france-cities", "1", "morph-kgc", "2.10.0", "3.0", "2026-11-28T09:00:00")], None)})
    data = M.load(root)
    sg = [r for r in data["rows"] if r["engine"] == "sg-java-translated"]
    assert [r["vlabel"] for r in sg] == ["2.6.4 + rml2sg 0.5.4"]


def test_population_optional(tmp_path):
    root = fixture_root(tmp_path, {"2027-Q1": ([row("gtfs-france-cities", "1", "morph-kgc", "2.10.0", "5.0", "2027-03-02T10:00:00")], None)})
    out = str(tmp_path / "site")
    B.build(out, root=root)
    assert "n/a" in open(os.path.join(out, "data.html"), encoding="utf-8").read()
    with open(os.path.join(root, "snapshot", "population.csv"), "w", encoding="utf-8") as f:
        f.write("feed,sirens,authorities,population,source\nr83962,242000354,CA de Bastia,61234,test\n")
    out2 = str(tmp_path / "site2")
    B.build(out2, root=root)
    assert "61,234" in open(os.path.join(out2, "data.html"), encoding="utf-8").read()
