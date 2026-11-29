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

PAGES = ["index.html", "results.html", "engines.html", "campaigns.html", "submit.html", "data/results.json",
         "assets/style.css", "assets/results.js", "assets/table.js"]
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


def test_figures_referenced(built):
    out, data = built
    latest = M.latest_campaign(data)
    for name in ("panels", "lanes", "largest"):
        for ext in ("svg", "png"):
            assert os.path.exists(os.path.join(out, "figures", latest, "%s.%s" % (name, ext)))
    text = open(os.path.join(out, "results.html"), encoding="utf-8").read()
    assert "figures/%s/panels.svg" % latest in text and "figures/real-feeds.svg" in text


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
    for p in ["results.html", "engines.html", "campaigns.html"] + ["campaigns/%s.html" % c["id"] for c in data["campaigns"]]:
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
    assert M.classify("gtfs-france-catalog") == ("C8", "challenge", "catalog")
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
    assert M.campaign_of("validation-2026-11-28-v1") == ("2026-11-28", "provisional", "2026-11-28")
    assert M.campaign_of("tmp") is None
    assert M.campaign_of("2026-11-28")[2] < M.campaign_of("2026-Q4")[2]
