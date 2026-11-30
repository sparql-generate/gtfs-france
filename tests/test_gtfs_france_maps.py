"""GTFS France maps (gtfs_france/maps.py): the lines read from a feed."""
import os

import pytest

pytest.importorskip("geopandas")
pytest.importorskip("matplotlib")

from gtfs_france import maps as M  # noqa: E402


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
    """A rail trip between two stations takes the trace of Train Nomade when there is one, the
    open lines of SNCF Reseau otherwise, never a straight line when a path exists; a coach
    trip of the same feed is left out."""
    pytest.importorskip("scipy")
    import json
    src = tmp_path / "src"
    src.mkdir()
    monkeypatch.setattr(M, "SRC", str(src))
    monkeypatch.setattr(M, "DIAG", [])

    def line(coords, **props):
        return {"type": "Feature", "properties": props,
                "geometry": {"type": "LineString", "coordinates": coords}}

    # Train Nomade: a to b through a bend at (45.5, 4.5); SNCF Reseau: b to c through a bend
    # at (45.5, 5.5), and a closed straight line from b to c
    (src / "trainnomade-traces.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": [
        line([[4.0, 45.0], [4.5, 45.5], [5.0, 45.0]], code_uic_a="87000001", code_uic_b="87000002")]}))
    (src / "rfn-formes.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": [
        line([[5.0, 45.0], [5.5, 45.5], [6.0, 45.0]], mnemo="EXPLOITE"),
        line([[5.0, 45.0], [6.0, 45.0]], mnemo="FERME")]}))
    d = feeds / "r"
    d.mkdir(parents=True)
    write(d, "ROUTES", "route_id,route_type\nT,2\nC,3\n")
    write(d, "TRIPS", "trip_id,route_id,shape_id\nt1,T,\nt2,T,\nc1,C,\n")
    write(d, "STOPS", "stop_id,stop_lat,stop_lon,location_type\n"
                      "StopPoint:OCETER-87000001,45.0,4.0,0\nStopPoint:OCETER-87000002,45.0,5.0,0\n"
                      "c,45.0,6.0,0\n")
    write(d, "STOP_TIMES", "trip_id,stop_id,stop_sequence\n"
                           "t1,StopPoint:OCETER-87000001,1\nt1,StopPoint:OCETER-87000002,2\nt1,c,3\n"
                           "t2,c,1\nt2,StopPoint:OCETER-87000002,2\n"
                           "c1,StopPoint:OCETER-87000001,1\nc1,c,2\n")
    acc, passages, total = M.rail_on_tracks(["r"])
    assert total == 3
    assert passages == {"trace": 1, "tracks": 2, "straight": 0, "left out": 0}
    tops = [(max(a[1], b[1]) + 1) * M.GRID for (a, b) in acc]
    for lon in (4.5, 5.5):          # both paths go through their bend
        x, y = M.to_l93().transform(lon, 45.5)
        assert any(abs(t - y) < 2 * M.GRID for t in tops)
    assert max(acc.values()) == 2   # the two trips between b and c on the same cells


def test_coaches_on_roads(feeds, tmp_path, monkeypatch):
    """A coach trip follows the roads; a rail trip of the same feed is left out."""
    pytest.importorskip("scipy")
    import geopandas as gpd
    from shapely.geometry import LineString
    src = tmp_path / "src"
    (src / "route500").mkdir(parents=True)
    monkeypatch.setattr(M, "SRC", str(src))
    tr = M.to_l93()
    pts = [tr.transform(lon, lat) for lon, lat in ((4.0, 45.0), (4.5, 45.5), (5.0, 45.0))]
    gpd.GeoDataFrame({"ETAT": ["x", "x"]},
                     geometry=[LineString(pts[:2]), LineString(pts[1:])], crs=M.L93) \
        .to_file(src / "route500" / "TRONCON_ROUTE.shp", encoding="latin1")
    d = feeds / "c"
    d.mkdir(parents=True)
    write(d, "ROUTES", "route_id,route_type\nB,3\nT,2\n")
    write(d, "TRIPS", "trip_id,route_id,shape_id\nb1,B,\nt1,T,\n")
    write(d, "STOPS", "stop_id,stop_lat,stop_lon,location_type\na,45.0,4.0,0\nb,45.0,5.0,0\n")
    write(d, "STOP_TIMES", "trip_id,stop_id,stop_sequence\nb1,a,1\nb1,b,2\nt1,a,1\nt1,b,2\n")
    acc, passages, total = M.coaches_on_roads(["c"])
    assert (total, passages) == (1, {"roads": 1, "straight": 0})
    top = max((max(a[1], b[1]) + 1) * M.GRID for (a, b) in acc)
    assert abs(top - pts[1][1]) < 2 * M.GRID


def test_traces_lines(tmp_path):
    """The line traces of an operator: both directions of a line drawn once, MultiLineStrings
    split, the mode kept."""
    import json
    coords = [[4.80, 45.70], [4.85, 45.75], [4.90, 45.70]]
    f = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"sens": "Aller"},
         "geometry": {"type": "LineString", "coordinates": coords}},
        {"type": "Feature", "properties": {"sens": "Aller"},
         "geometry": {"type": "MultiLineString", "coordinates": [coords, [[4.8, 45.6], [4.9, 45.6]]]}}]}
    path = tmp_path / "t.json"
    path.write_text(json.dumps(f))
    lines = M.traces_lines([(str(path), True)])
    assert len(lines) == 2 and all(h for h, _ in lines)


def test_choose_place_and_overlaps():
    """The label of a city goes to the first free side of its circle, and two blocks that meet are
    reported."""
    from shapely.geometry import box
    frame = box(0, 0, 100, 100)
    taken = box(60, 40, 80, 60)                       # another label, right of the circle
    cands = [("right", box(55, 45, 75, 55)), ("left", box(5, 45, 25, 55)), ("above", box(30, 90, 50, 110))]
    assert M.choose_place(cands, taken, frame)[0] == "left"
    assert M.choose_place([cands[0], cands[2]], taken, frame) is None    # one meets, one leaves the frame
    assert M.overlaps([box(0, 0, 10, 10), box(5, 5, 15, 15), box(50, 50, 60, 60)]) == [(0, 1)]
    assert M.overlaps([box(0, 0, 10, 10)], [box(9, 9, 20, 20)]) == [(0, "other 0")]
    with pytest.raises(AssertionError):
        M.check_overlaps([box(0, 0, 10, 10), box(5, 5, 15, 15)], [])


def test_mode():
    assert [M.mode(t) for t in ("0", "1", "3", "109", "200", "700", "1400", "x")] == \
        ["tram", "metro", "bus", "rail", "coach", "bus", "funicular", "other"]


def test_stops_folded_into_stations_with_their_routes(feeds):
    d = feeds / "c"
    d.mkdir(parents=True)
    write(d, "STOPS", "stop_id,stop_name,stop_lat,stop_lon,location_type,parent_station\n"
                      "S,Gare,45.0,4.0,1,\nq1,Gare quai 1,45.0001,4.0001,0,S\nq2,Gare quai 2,45.0002,4.0002,0,S\n"
                      "p,Poste,45.1,4.1,0,\nn,Nowhere,45.2,4.2,0,\n")
    write(d, "ROUTES", "route_id,route_short_name,route_long_name,route_type,route_color,route_text_color\n"
                       "10,10,,3,FF0000,FFFFFF\n2,2,,3,zz,\nT,,Tram de la ville,0,,\n")
    write(d, "TRIPS", "trip_id,route_id\nt1,10\nt2,2\nt3,T\n")
    write(d, "STOP_TIMES", "trip_id,stop_id,stop_sequence\nt1,q1,1\nt1,p,2\nt2,q2,1\nt3,q1,1\nt3,p,2\n")
    stops, routes = M.stop_routes("c")
    by = {r.key: r for r in stops.itertuples()}
    assert set(by) == {"S", "p"}                       # quays in their station, n has no trip
    assert by["S"].name == "Gare" and set(by["S"].routes) == {"10", "2", "T"}
    r = routes.set_index("route_id")
    assert r.label["T"] == "Tram de la ville" and r.color["10"] == "FF0000" and r.color["2"] == ""
    w = M.web_stops(["c"], {"c": "City"})
    assert w["feeds"] == [["c", "City"]]
    gare = next(s for s in w["stops"] if s[2] == "Gare")
    # tram first, then the buses in natural order: 2 before 10
    assert [w["routes"][i][0] for i in gare[3]] == ["Tram de la ville", "2", "10"] and gare[4] == 0
