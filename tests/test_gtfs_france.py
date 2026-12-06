"""GTFS France: the snapshot script (gtfs_france/snapshot.py) and the workloads gtfs-france
and gtfs-france-feeds (gtfs_france.workloads, registered with the harness of kgc-bench)."""
import csv
import io
import os
import zipfile

import pytest

from harness import workloads as W

from gtfs_france import expected as E
from gtfs_france import snapshot as G
from gtfs_france import workloads as GW
from gtfs_france.workloads import CHALLENGES


def read(path):
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.reader(f))


def feed_zip(path, files):
    with zipfile.ZipFile(path, "w") as z:
        for name, text in files.items():
            z.writestr(name, text.encode("utf-8"))
    return path


SMALL = {
    # a BOM, CRLF, a quoted field, columns in another order, an extra column
    "agency.txt": "﻿agency_name,agency_id,agency_url,agency_timezone,extra\r\n"
                  "\"Réseau, urbain\",A1,http://a.example,Europe/Paris,x\r\n",
    "routes.txt": "route_id,route_short_name,route_type\nR1,1,3\n",          # agency_id omitted
    "trips.txt": "route_id,service_id,trip_id,shape_id\nR1,S1,T1,SH1\n",
    "stops.txt": "stop_id,stop_name,stop_lat,stop_lon\nP1,Gare,45.4,4.39\n\n",
    "stop_times.txt": "trip_id,arrival_time,departure_time,stop_id,stop_sequence\n"
                      "T1,25:10:00,25:10:00,P1,1\n",
    "calendar_dates.txt": "service_id,date,exception_type\nS1,20261127,1\nS1,20261128,2\n",
    "shapes.txt": "shape_id,shape_pt_lat,shape_pt_lon,shape_pt_sequence\nSH1,45.4,4.39,2\nSH1,45.5,4.4,1\n",
}


def test_build_feed_madrid_layout(tmp_path):
    z = feed_zip(str(tmp_path / "f.zip"), {"gtfs/" + k: v for k, v in SMALL.items()})
    out = str(tmp_path / "feed")
    G.build_feed("f", z, out)
    for table, (_, cols) in G.TABLES.items():
        rows = read(os.path.join(out, table + ".csv"))
        assert rows[0] == cols, table
    agency = read(os.path.join(out, "AGENCY.csv"))
    assert agency[1][:2] == ["A1", "Réseau, urbain"]          # BOM, quoting, column order
    assert read(os.path.join(out, "ROUTES.csv"))[1][1] == "A1"  # the only agency filled in
    cd = read(os.path.join(out, "CALENDAR_DATES.csv"))[1:]
    assert cd == [["S1", "2026-11-27", "1"], ["S1", "2026-11-28", "0"]]
    assert len(read(os.path.join(out, "STOPS.csv"))) == 2      # blank line dropped
    assert read(os.path.join(out, "STOP_TIMES.csv"))[1][1] == "25:10:00"
    assert read(os.path.join(out, "CALENDAR.csv")) == [G.TABLES["CALENDAR"][1]]   # absent file
    assert "calendar.txt: absent" in open(os.path.join(out, "NOTES.txt")).read()
    # the order of the rows is kept (shape points out of sequence order)
    assert [r[3] for r in read(os.path.join(out, "SHAPES.csv"))[1:]] == ["2", "1"]


def test_norail_filter(tmp_path):
    files = dict(SMALL)
    files["routes.txt"] = "route_id,route_short_name,route_type\nR1,1,3\nRER,A,2\n"
    files["trips.txt"] = "route_id,service_id,trip_id,shape_id\nR1,S1,T1,SH1\nRER,S1,T2,SH2\n"
    files["stop_times.txt"] += "T2,08:00:00,08:00:00,P1,1\n"
    files["shapes.txt"] += "SH2,48.8,2.3,1\n"
    z = feed_zip(str(tmp_path / "f.zip"), files)
    G.build_feed("f", z, str(tmp_path / "f"), "norail")
    assert [r[0] for r in read(tmp_path / "f" / "ROUTES.csv")[1:]] == ["R1"]
    assert [r[2] for r in read(tmp_path / "f" / "TRIPS.csv")[1:]] == ["T1"]
    assert [r[0] for r in read(tmp_path / "f" / "STOP_TIMES.csv")[1:]] == ["T1"]
    assert {r[0] for r in read(tmp_path / "f" / "SHAPES.csv")[1:]} == {"SH1"}
    assert len(read(tmp_path / "f" / "STOPS.csv")) == 2          # stops are kept


def test_territory_rule():
    def row(rid, ds, trips, nets, excl=""):
        return {"resource_id": str(rid), "dataset_id": ds, "trips": str(trips),
                "networks": "|".join(nets), "territory_excluded": excl}
    rows = [row(1, "a", 100, ["A", "B"]), row(2, "a", 50, ["A"]),       # inside the larger one
            row(3, "a", 40, ["C"]),                                       # another network, kept
            row(4, "b", 30, ["B"]),                                       # inside feed 1
            row(5, "c", 20, []), row(6, "d", 10, ["D"], "licence x")]
    assert [r["resource_id"] for r in G.territory(rows)] == ["1", "3", "5"]


def test_city_ladder_and_series():
    assert [lvl for lvl, _, _ in G.CITIES] == list(range(1, 11)) and G.TERRITORY_LEVEL == 11
    assert G.K_SERIES == sorted(G.K_SERIES)


def test_hash_rule_is_stable_and_nested():
    rows = [{"resource_id": str(i), "trips": str(i % 7)} for i in range(200)]
    key = G.order_key("hash", "gtfs-france-2026-11-28")
    a = [r["resource_id"] for r in sorted(rows, key=key)]
    b = [r["resource_id"] for r in sorted(reversed(rows), key=key)]
    assert a == b
    assert a[:10] == [r["resource_id"] for r in sorted(rows[:150] + rows[150:], key=key)][:10]
    assert [r["resource_id"] for r in sorted(rows, key=G.order_key("hash", "other"))] != a


def test_exclusion_rules():
    ds = {"id": "x", "type": "public-transit"}
    base = {"title": "Réseau urbain", "licence": "lov2", "available": True, "permanent_url": "u",
            "has_shapes": True, "modes": "bus", "end_date": "2027-01-01", "trips": 10}
    assert G.exclusion(base, ds, "2026-11-28") == ""
    assert G.exclusion(dict(base, title="Agrégat des réseaux"), ds, "2026-11-28").startswith("regional aggregate")
    assert G.exclusion(dict(base, licence="mobility-licence"), ds, "2026-11-28") == "licence mobility-licence"
    assert G.exclusion(dict(base, has_shapes=False), ds, "2026-11-28") == "no shapes"
    assert G.exclusion(dict(base, modes="bus rail"), ds, "2026-11-28").startswith("rail")
    assert G.exclusion(dict(base, end_date="2026-01-01"), ds, "2026-11-28") == "expired"
    core = {"id": "6853c089b3ed5781f6adfdf7", "type": "public-transit"}
    assert G.exclusion(dict(base, has_shapes=False, modes="rail"), core, "2026-11-28") == ""


def test_build_scale_layouts(tmp_path, monkeypatch):
    monkeypatch.setattr(G, "DATA", str(tmp_path))
    for feed in ["sncf", "r1"]:
        z = feed_zip(str(tmp_path / (feed + ".zip")), SMALL)
        G.build_feed(feed, z, str(tmp_path / "feeds" / feed))
    G.build_scale("rail", 2, ["sncf", "r1"])
    d = tmp_path / "rail" / "2"
    feeds = read(d / "FEEDS.csv")
    assert feeds[0][:2] == ["feed", "agency"] and [r[0] for r in feeds[1:]] == ["sncf", "r1"]
    assert feeds[2][feeds[0].index("stops")] == str(d / "STOPS-r1.csv")
    assert os.path.islink(d / "STOPS-r1.csv") and read(d / "STOPS-r1.csv")[1][0] == "P1"
    concat = read(d / "concat" / "STOPS.csv")
    assert concat[0][0] == "feed_id" and [r[0] for r in concat[1:]] == ["sncf", "r1"]


def test_gtfs_france_mapping():
    text = GW.GTFSFrance.rml()
    assert "transport.linkeddata.es/madrid/" not in text
    assert text.count("http://transport.linkeddata.es/{feed_id}/") == 13   # every local IRI
    assert text.count('rr:child "feed_id"; rr:parent "feed_id"') == 12      # every join
    assert text.count("a rr:TriplesMap") == GW.GTFSFrance.rml(
        open(W.GTFS.mapping, encoding="utf-8").read()).count("a rr:TriplesMap")
    from rdflib import Graph
    g = Graph().parse(data=text, format="turtle")
    R2 = "http://www.w3.org/ns/r2rml#"
    from rdflib import URIRef
    assert len(set(g.subjects(URIRef(R2 + "subjectMap"), None))) == 13
    for rom in g.subjects(URIRef(R2 + "parentTriplesMap"), None):
        children = {str(g.value(jc, URIRef(R2 + "child"))) for jc in g.objects(rom, URIRef(R2 + "joinCondition"))}
        assert "feed_id" in children and len(children) == 2


def test_gtfs_france_feeds_mapping(tmp_path, monkeypatch):
    d = tmp_path / "k" / "2"
    d.mkdir(parents=True)
    (d / "FEEDS.csv").write_text("feed\nsncf\nr42\n")
    monkeypatch.setattr(G, "DATA", str(tmp_path))
    w = GW.GTFSFranceFeeds("k")
    assert w.feeds(2) == ["sncf", "r42"]
    job = w.job(2, str(tmp_path / "work"))
    text = open(job["rml_relative"], encoding="utf-8").read()
    assert text.count("a rr:TriplesMap") == 2 * open(W.GTFS.mapping, encoding="utf-8").read().count("a rr:TriplesMap")
    assert '"STOPS-r42.csv"' in text and "http://transport.linkeddata.es/r42/metro/stops/" in text
    assert "/madrid/" not in text
    # the IRIs of gtfs-france for the same feed
    assert GW.GTFSFrance.rml().count("http://transport.linkeddata.es/{feed_id}/metro/stops/") == \
        text.count("http://transport.linkeddata.es/r42/metro/stops/")


def test_registered():
    for series in ("rail", "cities", "k"):
        assert {"gtfs-france-" + series, "gtfs-france-%s-feeds" % series} <= set(W.ALL)
    assert W.ALL["gtfs-france-cities"].data_dir(11) == os.path.join(G.DATA, "cities", "11", "concat")




def write_csv(path, header, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(header)
        w.writerows(rows)


def test_iri_safe():
    assert E.iri_safe("A:B C/é") == "A%3AB%20C%2Fé"
    assert E.iri_safe("a-b._~") == "a-b._~"


def test_expected_geometry_and_trip_bounds(tmp_path):
    write_csv(tmp_path / "SHAPES.csv", ["feed_id", "shape_id", "shape_pt_lat", "shape_pt_lon", "shape_pt_sequence", "shape_dist_traveled"],
              [["f", "S", "45.1", "4.1", "10", ""], ["f", "S", "45.0", "4.0", "2", ""], ["g", "S", "1", "2", "1", ""]])
    write_csv(tmp_path / "STOP_TIMES.csv", ["feed_id", "trip_id", "arrival_time", "departure_time", "stop_id", "stop_sequence"],
              [["f", "T", "08:10:00", "08:11:00", "P2", "2"], ["f", "T", "08:00:00", "08:01:00", "P1", "1"],
               ["f", "T", "25:00:00", "", "P3", "3"]])
    out = io.StringIO()
    assert E.geometry(str(tmp_path), out) == 4
    nt = out.getvalue()
    assert '"LINESTRING(4.0 45.0, 4.1 45.1)"' in nt          # the order of the sequence
    assert "<http://transport.linkeddata.es/g/metro/shape/S>" in nt   # the feed in the IRI
    out = io.StringIO()
    assert E.trip_bounds(str(tmp_path), out) == 2
    assert '#firstDeparture> "08:01:00"' in out.getvalue() and '#lastArrival> "25:00:00"' in out.getvalue()


def test_feed_names(tmp_path):
    # FEEDS.csv has the layout of gtfs-feeds: the feed, then the location of each table
    write_csv(tmp_path / "FEEDS.csv", ["feed", "agency", "stops"],
              [["r1", "/data/AGENCY-r1.csv", "/data/STOPS-r1.csv"], ["r2", "/data/AGENCY-r2.csv", "/data/STOPS-r2.csv"]])
    assert E.feed_names(str(tmp_path)) == ["r1", "r2"]


def test_expected_issues():
    recs = [{"id": 7, "metadata": {"issues_count": {"DuplicateStops": 3},
                                   "networks_start_end_dates": {"Le Réseau": {"start_date": "2026-01-01", "end_date": "2026-12-31"}}}}]
    out = io.StringIO()
    assert E.issues(recs, out) == 7
    nt = out.getvalue()
    assert '<https://transport.data.gouv.fr/resources/7#issues-DuplicateStops> <http://www.w3.org/ns/dqv#value> "3"^^' in nt
    assert "#network-Le%20Réseau>" in nt and '"Le Réseau"' in nt


def test_france_module_mappings():
    for c in ("lists", "lv-join"):
        w = W.ALL["gtfs-france-cities-" + c]
        text = open(w.mapping, encoding="utf-8").read()
        assert "/madrid/" not in text and "{feed_id}" in text
        from rdflib import Graph
        Graph().parse(data=text, format="turtle")
    lv = open(W.ALL["gtfs-france-cities-lv-join"].mapping, encoding="utf-8").read()
    assert lv.count('rml:parent "feed_id" ; rml:child "feed_id"') == 2


def test_shapes_challenge_and_control():
    j, c = W.ALL["gtfs-france-cities-shapes"].rml(), W.ALL["gtfs-france-cities-shapes0"].rml()
    for t in (j, c):
        assert t.count("a rr:TriplesMap") == 2 and "<shapes_0>" in t and "<shapePoints_0>" in t
    assert j.count("rr:RefObjectMap") == 1 and 'rr:child "feed_id"' in j
    assert "RefObjectMap" not in c and "{feed_id}/metro/shape_point/{shape_id}-{shape_pt_sequence}" in c


def test_fn_subject_on_gtfs_france(tmp_path):
    j = W.ALL["gtfs-france-cities-fn-subject"].job(1, str(tmp_path / "a"))
    t = open(j["rml_absolute"], encoding="utf-8").read()
    assert t.count("functionExecution") == 2 and "{feed_id}" in t and "/madrid/" not in t
    assert j["sg_query"] is None
    c = open(W.ALL["gtfs-france-cities-fn-subject0"].job(1, str(tmp_path / "b"))["rml_absolute"], encoding="utf-8").read()
    assert "functionExecution" not in c


def test_catalog_nested(tmp_path, monkeypatch):
    cat = tmp_path / "catalog"
    cat.mkdir(parents=True)
    import json
    (cat / "datasets-2026-11-28.json").write_text(json.dumps(
        [{"id": "d1", "title": "T", "licence": "lov2", "resources": [{"id": 1, "format": "GTFS"}, {"id": 2, "format": "csv"}]}]))
    monkeypatch.setattr(G, "DATA", str(tmp_path))
    w = GW.GTFSFranceCatalog()
    assert w.ensure_data(2)
    data = json.load(open(os.path.join(w.data_dir(2), "datasets.json")))
    assert [d["id"] for d in data] == ["d1", "copy-1-d1"] and data[1]["resources"][0]["id"] == "copy-1-1"
    text = open(w.job(2, str(tmp_path / "w"))["rml_absolute"], encoding="utf-8").read()
    assert w.data_dir(2) + "/datasets.json" in text and "rml:IterableField" in text


def test_raw_codes(tmp_path):
    w = W.ALL["gtfs-france-cities-raw"]
    g = w.graph("/data/")
    from rdflib import Namespace
    R = Namespace("http://w3id.org/rml/")
    G2 = Namespace(w.GREL)
    fes = list(g.subjects(R.function, G2.string_replace))
    assert len(fes) == 1 and len(list(g.objects(fes[0], R.input))) == 3


def test_ntnormalise():
    from harness import ntnormalise as N
    l = '<http://x/P%C3%A9rigord%20v%3Ab> <http://p> "0.000"^^<http://www.w3.org/2001/XMLSchema#double> .\n'
    assert N.line(l) == '<http://x/Périgord%20v%3Ab> <http://p> "0.0E0"^^<http://www.w3.org/2001/XMLSchema#double> .\n'
    assert N.line('<http://x/a> <http://p> "100%C3%A9" .\n') == '<http://x/a> <http://p> "100%C3%A9" .\n'   # literals kept
    assert [N.canonical_double(v) for v in ("150.0", "4.39", "45.40000", "1e-7", "-2", "x")] == \
        ["1.5E2", "4.39E0", "4.54E1", "1.0E-7", "-2.0E0", "x"]
    assert W.ALL["gtfs-france-cities"].normalise and W.ALL["gtfs-france-cities-shapes0"].normalise
    assert not getattr(W.ALL["gtfs"], "normalise", False)


def test_expressive_workloads(tmp_path):
    w = W.ALL["gtfs-france-k-issues"]
    j = w.job(10, str(tmp_path))
    assert j["rml_absolute"] is None and j["sg_query"].endswith("c3-issues.rqg")
    assert j["sa_query"].endswith("c3-issues.sa.sparql") and j["shexml_mapping"].endswith("c3-issues.shexml")
    assert W.ALL["gtfs-france-k-geometry"].data_dir(10).endswith("k/10/concat")
    assert W.ALL["gtfs-france-k-stops"].data_dir(10).endswith("k/10")
    for c, (sg, sa, shex, _) in GW.GTFSFranceExpressive.FILES.items():
        for f in (sg, sa, shex):
            assert f is None or os.path.exists(os.path.join(CHALLENGES, "existence", f)), f


def test_names_of_the_scales():
    """Every scale of scales.csv has its stable name (NAMES), each name once; the levels of
    the cities series and of the territory all have one."""
    rows = list(csv.DictReader(open(G.SCALES, encoding="utf-8")))
    names = [r["name"] for r in rows]
    assert len(set(names)) == len(names)
    for r in rows:
        assert G.NAMES[(r["series"], int(r["scale"]))] == r["name"]
    assert {s for (series, s) in G.NAMES if series == "cities"} == set(range(1, G.TERRITORY_LEVEL + 1))
    assert G.NAMES[("cities", 7)] == "gtfs-lyon"


def test_link_name(tmp_path, monkeypatch):
    monkeypatch.setattr(G, "DATA", str(tmp_path))
    (tmp_path / "cities" / "7").mkdir(parents=True)
    G.link_name({"series": "cities", "scale": "7", "name": "gtfs-lyon"})
    G.link_name({"series": "cities", "scale": "7", "name": "gtfs-lyon"})   # again: replaced
    assert os.readlink(tmp_path / "names" / "gtfs-lyon") == os.path.join("..", "cities", "7")
    assert (tmp_path / "names" / "gtfs-lyon").is_dir()


def test_unpack_catalog(tmp_path, monkeypatch):
    """The catalogue of the snapshot, as recorded, unpacked into data/catalog/."""
    import argparse
    monkeypatch.setattr(G, "DATA", str(tmp_path))
    G.cmd_unpack_catalog(argparse.Namespace(date="2026-11-28"))
    d = tmp_path / "catalog"
    assert (d / "candidates.csv").exists() and (d / "datasets-2026-11-28.json").exists()
    assert len(list((d / "datasets").iterdir())) == 493


def test_redact_url():
    """An access key of a producer, published in the catalogue, is not copied."""
    u = "https://app.mecatran.com/utw/ws/gtfsfeed/static/x?apiKey=0123abcd&type=gtfs"
    assert G.redact_url(u) == "https://app.mecatran.com/utw/ws/gtfsfeed/static/x?apiKey=REDACTED&type=gtfs"
    assert G.redact_url("https://a/b?Key=abc") == "https://a/b?Key=REDACTED"
    assert G.redact_url("https://a/GTFS.zip") == "https://a/GTFS.zip"
    for r in csv.DictReader(open(G.MANIFEST, encoding="utf-8")):
        assert G.redact_url(r["original_url"]) == r["original_url"], r["feed"]


def test_member_names_between_double_quotes():
    """A member name of the catalogue is data (network names with an apostrophe, "May'bus"):
    a query that puts it in a JSONPath puts it between double quotes, never in $['...'], an
    invalid path for such a name (run11 of the dedicated server: the dates of these networks
    were lost by both SPARQL-Generate implementations)."""
    d = os.path.join(CHALLENGES, "existence")
    for f in os.listdir(d):
        if f.endswith(".rqg"):
            q = open(os.path.join(d, f), encoding="utf-8").read()
            assert "CONCAT(\"$['\"" not in q, f
    q = open(os.path.join(d, "c3-issues.rqg"), encoding="utf-8").read()
    assert q.count('CONCAT("$[\\"", ') == 2
