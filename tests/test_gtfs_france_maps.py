"""GTFS France maps (scripts/gtfs_france_maps.py): the lines read from a feed."""
import importlib.util
import os

import pytest

pytest.importorskip("geopandas")
pytest.importorskip("matplotlib")

from harness import ROOT

spec = importlib.util.spec_from_file_location("gtfs_france_maps",
                                              os.path.join(ROOT, "scripts", "gtfs_france_maps.py"))
M = importlib.util.module_from_spec(spec)
spec.loader.exec_module(M)


def write(d, name, text):
    with open(os.path.join(d, name + ".csv"), "w", encoding="utf-8") as f:
        f.write(text)


@pytest.fixture
def feeds(tmp_path, monkeypatch):
    monkeypatch.setattr(M, "FEEDS", str(tmp_path / "feeds"))
    monkeypatch.setattr(M, "ZIPS", str(tmp_path / "zips"))
    monkeypatch.setattr(M, "CACHE", str(tmp_path / "cache"))
    return tmp_path / "feeds"


def test_heavy_type():
    assert [M.heavy_type(t) for t in ("0", "1", "2", "3", "4", "109", "700", "x", None)] == \
        [True, True, True, False, False, True, False, False, False]


def test_shapes_deduplicated_and_typed(feeds):
    d = feeds / "a"
    d.mkdir(parents=True)
    write(d, "ROUTES", "route_id,route_type\nT,0\nB,3\n")
    write(d, "TRIPS", "trip_id,route_id,shape_id\nt1,T,s1\nt2,B,s2\nt3,B,s3\n")
    pts = "shape_id,shape_pt_lat,shape_pt_lon,shape_pt_sequence\n"
    for sid, lat0 in (("s1", 45.40), ("s2", 45.50), ("s3", 45.50)):   # s3 is s2 again
        pts += "".join("%s,%f,4.38,%d\n" % (sid, lat0 + i * 0.01, i + 1) for i in range(3))
    write(d, "SHAPES", pts)
    lines = M.network("a")
    assert sorted(h for h, _ in lines) == [False, True]
    assert all(len(xy) >= 2 for _, xy in lines)


def test_stop_to_stop_without_shapes(feeds):
    d = feeds / "b"
    d.mkdir(parents=True)
    write(d, "ROUTES", "route_id,route_type\nR,2\n")
    write(d, "TRIPS", "trip_id,route_id,shape_id\nt1,R,\nt2,R,\n")
    write(d, "SHAPES", "shape_id,shape_pt_lat,shape_pt_lon,shape_pt_sequence\n")
    write(d, "STOPS", "stop_id,stop_lat,stop_lon,location_type\n"
                      "x,45.0,4.0,0\ny,45.1,4.1,0\nz,45.2,4.2,0\nfar,0,0,0\n")
    # t2 runs t1 backwards, and its sequence is out of order in the file
    write(d, "STOP_TIMES", "trip_id,stop_id,stop_sequence\n"
                           "t1,x,1\nt1,y,2\nt1,z,3\nt2,y,2\nt2,z,1\nt2,x,3\nt2,far,4\n")
    lines = M.network("b")
    # x-y, y-z, and nothing to the stop at (0, 0); t2 adds nothing
    assert len(lines) == 2 and all(h for h, _ in lines)


def test_rail_on_tracks(feeds, tmp_path, monkeypatch):
    """A rail trip between two stations is drawn along the open line, not straight; a coach
    trip of the same feed is left out."""
    pytest.importorskip("scipy")
    import json
    src = tmp_path / "src"
    src.mkdir()
    monkeypatch.setattr(M, "SRC", str(src))
    monkeypatch.setattr(M, "DIAG", [])
    # an open line with a bend through (45.5, 4.5), and a closed straight line
    rfn = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"mnemo": "EXPLOITE"},
         "geometry": {"type": "LineString", "coordinates": [[4.0, 45.0], [4.5, 45.5], [5.0, 45.0]]}},
        {"type": "Feature", "properties": {"mnemo": "FERME"},
         "geometry": {"type": "LineString", "coordinates": [[4.0, 45.0], [5.0, 45.0]]}}]}
    (src / "rfn-formes.geojson").write_text(json.dumps(rfn))
    d = feeds / "r"
    d.mkdir(parents=True)
    write(d, "ROUTES", "route_id,route_type\nT,2\nC,3\n")
    write(d, "TRIPS", "trip_id,route_id,shape_id\nt1,T,\nt2,T,\nc1,C,\n")
    write(d, "STOPS", "stop_id,stop_lat,stop_lon,location_type\na,45.0,4.0,0\nb,45.0,5.0,0\n")
    write(d, "STOP_TIMES", "trip_id,stop_id,stop_sequence\n"
                           "t1,a,1\nt1,b,2\nt2,b,1\nt2,a,2\nc1,a,1\nc1,b,2\n")
    segs, routed, npairs, unrouted, trips = M.rail_on_tracks(["r"])
    assert (routed, npairs, unrouted, trips) == (1, 1, 0, 2)
    assert {c for c, _ in segs} == {2}
    top = max(xy[:, 1].max() for _, xy in segs)
    x, y = M.to_l93().transform(4.5, 45.5)
    assert abs(top - y) < 100       # the path goes through the bend
