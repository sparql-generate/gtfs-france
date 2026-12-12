#!/usr/bin/env python3
"""Maps of the scales of GTFS France, drawn from the feeds of the snapshot.

  scales-cities.png     the national view: the regions, the rail core (its rail trips laid
                        on the tracks of SNCF Reseau, width by trips), the regional aggregate of
                        Auvergne-Rhone-Alpes (its shapes, in place), and one magnifying
                        circle per city of the cities series (its shapes, or the segments
                        between consecutive stops of its trips when it has none), each named
                        in the margin. 16 x 14.3 cm.
  scales-territory.png  the whole territory (every stop of its feeds) and the feeds of the
                        k series, with insets for the overseas territories. 16 x 10.1 cm.
  scales.png            (--only scales) every scale on one compact map (12.2 x 7.9 cm): the cities 1 to 8
                        magnified, the rail core and Auvergne-Rhone-Alpes in place, the stops
                        of the territory behind, the feeds of k 100 as points.

Inputs (read only): snapshot/scales.csv, the normalised feeds
data/feeds/<feed>/ (or the archive data/zips/<feed>.zip of a feed not
normalised), and boundaries, downloaded on first use into data/maps/src/:
  departements.geojson, regions.geojson  IGN ADMIN EXPRESS, Licence Ouverte, via
                                         https://github.com/gregoiredavid/france-geojson
  ne_10m_admin_0_countries.zip           Natural Earth, public domain
  rfn-formes.geojson                     SNCF Reseau, shapes of the lines of the national rail
                                         network, ODbL
The lines of every feed are cached in data/maps/cache/ (delete it to recompute).

Needs geopandas (>= 1.0), matplotlib, pyproj and scipy, which requirements.txt does not list; the font
is Liberation Sans Narrow (matplotlib falls back to its default font without it).

  web/*.geojson         (--only web) the layers of the interactive map of the site: the network
                        of every city, the rail core on the tracks, its coaches on the roads,
                        the feeds of k 10, k 50 and k 100 by tier, simplified (a few MB in all);
  web/stops-*.json      the served stops of each layer, one point per station, with their
                        routes (fetched by the map only when it is zoomed in).

Usage: python3 -m gtfs_france.maps [--only cities|territory|scales|coaches|web] [--out DIR] [--dpi 300]
"""

import argparse
import csv
import io
import json
import os
import pickle
import sys
import zipfile

import numpy as np
import pandas as pd
import geopandas as gpd
import shapely
import shapely.affinity
from shapely.geometry import box
from pyproj import Transformer

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patheffects as pe
from matplotlib.collections import LineCollection
from matplotlib.patches import Circle, Rectangle

from gtfs_france import snapshot as _S  # noqa: E402
BENCH = _S.ROOT
FEEDS = os.path.join(_S.DATA, "feeds")
ZIPS = os.path.join(_S.DATA, "zips")
WL = _S.WL
SRC = os.path.join(_S.DATA, "maps/src")
CACHE = os.path.join(_S.DATA, "maps/cache")
OUT = os.path.join(BENCH, "maps")
SOURCES_URL = {
    "departements.geojson":
        "https://raw.githubusercontent.com/gregoiredavid/france-geojson/master/departements.geojson",
    "regions.geojson":
        "https://raw.githubusercontent.com/gregoiredavid/france-geojson/master/regions.geojson",
    "ne_10m_admin_0_countries.zip":
        "https://naciscdn.org/naturalearth/10m/cultural/ne_10m_admin_0_countries.zip",
    # SNCF Reseau, « Fichier de formes des lignes du Reseau Ferre National », ODbL
    "rfn-formes.geojson":
        "https://ressources.data.sncf.com/api/explore/v2.1/catalog/datasets/"
        "formes-des-lignes-du-rfn/exports/geojson",
    # Train Nomade, « Traces ferroviaires entre deux arrets en France », ODbL (monthly: the
    # copy used is the first one downloaded)
    "trainnomade-traces.geojson": "https://api.trainnomade.fr/donnees/v1/traces-ferroviaires.geojson",
}
# IGN, ROUTE 500 (last edition, 2021-11-03), Licence Ouverte: the coach map only (--only coaches)
ROUTE500_URL = ("https://data.geopf.fr/telechargement/download/ROUTE500/"
                "ROUTE500_3-0__SHP_LAMB93_FXX_2021-11-03/ROUTE500_3-0__SHP_LAMB93_FXX_2021-11-03.7z")


def fetch_route500():
    """Download ROUTE 500 and extract its road sections (needs py7zr)."""
    import shutil
    import urllib.request
    import py7zr
    out = os.path.join(SRC, "route500")
    if os.path.exists(os.path.join(out, "TRONCON_ROUTE.shp")):
        return
    arc = os.path.join(SRC, "route500.7z")
    if not os.path.exists(arc):
        print("fetching", ROUTE500_URL)
        with urllib.request.urlopen(ROUTE500_URL, timeout=600) as r, open(arc + ".part", "wb") as f:
            shutil.copyfileobj(r, f)
        os.replace(arc + ".part", arc)
    with py7zr.SevenZipFile(arc) as z:
        names = [n for n in z.getnames() if "/RESEAU_ROUTIER/TRONCON_ROUTE." in n]
        z.extract(path=os.path.join(out, "tmp"), targets=names)
    for n in names:
        shutil.move(os.path.join(out, "tmp", n), os.path.join(out, os.path.basename(n)))
    shutil.rmtree(os.path.join(out, "tmp"))


def fetch_sources():
    """Download the boundaries that are missing."""
    import urllib.request
    os.makedirs(SRC, exist_ok=True)
    for name, url in SOURCES_URL.items():
        path = os.path.join(SRC, name)
        if not os.path.exists(path):
            print("fetching", url)
            with urllib.request.urlopen(url, timeout=120) as r, open(path + ".part", "wb") as f:
                f.write(r.read())
            os.replace(path + ".part", path)

L93 = "EPSG:2154"
KM = 1000.0

# ---------------------------------------------------------------- style
FONT = "Liberation Sans Narrow"
INK = "#2b2b2b"
SEA = "#d6e6ec"
SEA_EDGE = "#a9c6d1"
LAND = "#efe6d2"
NEIGHBOUR = "#e2e0dc"
NEIGHBOUR_TEXT = "#9a968f"
REGION_EDGE = "#ffffff"
REGION_TEXT = "#8c7b5c"
# the label of the region over its own dense lines: darker, on a light box, so that the bottom
# of the letters stays legible
REGION_LABEL = "#5e4f34"
REGION_BOX = dict(boxstyle="square,pad=0.18", facecolor="white", edgecolor="none", alpha=0.8)
ARA_FILL = "#e3d2ad"
ARA_LINE = "#a88a55"
RAIL = "#4a4a4a"
NET_HEAVY = "#8e1b1b"     # rail, metro, tram, funicular, cable car
NET_BUS = "#d2553a"       # bus, coach, ferry
LOUPE_EDGE = "#7a1f1f"
LOUPE_LAND = "#f8f3e8"
K_TIERS = [(10, "#7a1f1f", "the 10 smallest feeds (k 10)"),
           (50, "#d9682f", "11th to 50th (k 50)"),
           (100, "#f2c14e", "51st to 100th (k 100)")]

plt.rcParams.update({
    "font.family": FONT, "font.size": 7, "text.color": INK,
    "savefig.facecolor": "white", "figure.facecolor": "white",
})
HALO = [pe.withStroke(linewidth=2.2, foreground="white")]

# ---------------------------------------------------------------- data access


def read_table(feed, name, usecols):
    """A table of a feed, normalised (feeds/<feed>/NAME.csv) or raw (zips/<feed>.zip)."""
    path = os.path.join(FEEDS, feed, name + ".csv")
    if os.path.exists(path):
        if os.path.getsize(path) == 0:
            return pd.DataFrame(columns=usecols)
        return pd.read_csv(path, usecols=lambda c: c in usecols, dtype=str)
    zpath = os.path.join(ZIPS, feed + ".zip")
    with zipfile.ZipFile(zpath) as z:
        members = {os.path.basename(m).lower(): m for m in z.namelist()}
        m = members.get(name.lower() + ".txt")
        if m is None:
            return pd.DataFrame(columns=usecols)
        with z.open(m) as f:
            return pd.read_csv(io.TextIOWrapper(f, encoding="utf-8-sig"),
                               usecols=lambda c: c in usecols, dtype=str)


def to_l93():
    return Transformer.from_crs("EPSG:4326", L93, always_xy=True)


def stops_lonlat(feed):
    s = read_table(feed, "STOPS", ["stop_id", "stop_lat", "stop_lon", "location_type"])
    s["lat"] = pd.to_numeric(s["stop_lat"], errors="coerce")
    s["lon"] = pd.to_numeric(s["stop_lon"], errors="coerce")
    s = s.dropna(subset=["lat", "lon"])
    return s[(s.lat != 0) | (s.lon != 0)]


def heavy_type(t):
    """GTFS route types drawn as heavy lines: tram, metro, rail, cable, funicular."""
    try:
        t = int(t)
    except (TypeError, ValueError):
        return False
    return t in (0, 1, 2, 5, 6, 7, 12) or 100 <= t < 200 or 400 <= t < 600 or 900 <= t < 1000 \
        or 1300 <= t < 1500


METRO_BOX = (-5.5, 41.2, 10.0, 51.3)   # lon/lat of metropolitan France and its margins


def in_metro(lon, lat):
    return (lon > METRO_BOX[0]) & (lon < METRO_BOX[2]) & (lat > METRO_BOX[1]) & (lat < METRO_BOX[3])


_FRANCE = None


def in_france(lon, lat):
    """True for a point on metropolitan French land (3 km of tolerance at the coast)."""
    global _FRANCE
    if _FRANCE is None:
        reg = gpd.read_file(os.path.join(SRC, "regions.geojson")).to_crs(L93)
        _FRANCE = reg.union_all().buffer(3 * KM)
        shapely.prepare(_FRANCE)
    x, y = to_l93().transform(np.asarray(lon), np.asarray(lat))
    return shapely.contains_xy(_FRANCE, x, y)


# ---------------------------------------------------------------- the line traces of the operators

# Feeds without shapes.txt whose networks the maps draw from the line traces that their
# operators publish (the maps only: the data of the benchmark are not changed).
# Lyon, TCL: SYTRAL Mobilites on data.grandlyon.com, Licence Ouverte 2.0 (« Lignes de bus du
# reseau TCL (v2) », « Lignes de tramway du reseau TCL (v2) », « Lignes de metro et funiculaire
# du reseau TCL (v2) », the licence of the last one confirmed by Maxime on 2026-11-28).
LYON_WFS = "https://data.grandlyon.com/geoserver/sytral/ows"
OPERATOR_TRACES = {"tcl": [(LYON_WFS, "sytral:tcl_sytral.tcllignebus_2_0_0", False),
                           (LYON_WFS, "sytral:tcl_sytral.tcllignetram_2_0_0", True),
                           (LYON_WFS, "sytral:tcl_sytral.tcllignemf_2_0_0", True)]}
FROM_FEED = {}     # route types drawn from the feed with the traces (none since the metro layer)


def wfs_file(layer):
    return layer.replace(":", "_") + ".json"


def fetch_operator_traces():
    """Download the line traces of OPERATOR_TRACES (GetFeature, GeoJSON) into SRC."""
    import urllib.parse
    import urllib.request
    for layers in OPERATOR_TRACES.values():
        for url, layer, _ in layers:
            path = os.path.join(SRC, wfs_file(layer))
            if os.path.exists(path):
                continue
            q = urllib.parse.urlencode({"service": "WFS", "version": "2.0.0", "request": "GetFeature",
                                        "typeNames": layer, "outputFormat": "application/json",
                                        "srsName": "EPSG:4326"})
            print("fetching", url + "?" + q)
            with urllib.request.urlopen(url + "?" + q, timeout=300) as r, open(path + ".part", "wb") as f:
                f.write(r.read())
            os.replace(path + ".part", path)


def traces_lines(files):
    """[(heavy, Nx2 array)] in Lambert-93 from GeoJSON files [(path, heavy)]."""
    lines, seen = [], set()
    for path, heavy in files:
        g = gpd.read_file(path).to_crs(L93)
        for geom in g.geometry.explode(index_parts=False):
            if geom is None or geom.is_empty:
                continue
            xy = np.asarray(shapely.simplify(geom, 5.0).coords)[:, :2]
            key = tuple(np.round(xy, -1).ravel())
            if len(xy) < 2 or key in seen:
                continue
            seen.add(key)
            lines.append((heavy, xy))
    return lines


def city_lines(feed):
    """The lines of a city: the line traces of its operator when the maps use them, else the
    shapes of its feed (or its stop-to-stop segments). Returns (lines, from traces)."""
    if feed in OPERATOR_TRACES:
        lines = traces_lines([(os.path.join(SRC, wfs_file(l)), h) for _, l, h in OPERATOR_TRACES[feed]])
        if feed in FROM_FEED:
            pairs, stop_xy, _ = stop_pairs([feed], FROM_FEED[feed])
            lines += [(True, np.array([stop_xy[u], stop_xy[v]])) for u, v in pairs]
        return lines, True
    return network(feed), False


def network(feed):
    """The lines of a feed in Lambert-93, as [(heavy, Nx2 array)], deduplicated.

    The shapes when the feed has some, otherwise the segments between consecutive stops
    of its trips. Cached."""
    os.makedirs(CACHE, exist_ok=True)
    cpath = os.path.join(CACHE, "net-%s.pkl" % feed)
    if os.path.exists(cpath):
        with open(cpath, "rb") as f:
            return pickle.load(f)
    tr = to_l93()
    trips = read_table(feed, "TRIPS", ["trip_id", "route_id", "shape_id"])
    routes = read_table(feed, "ROUTES", ["route_id", "route_type"])
    rheavy = dict(zip(routes.route_id, routes.route_type.map(heavy_type)))
    trips["heavy"] = trips.route_id.map(rheavy).fillna(False).astype(bool)
    sh = read_table(feed, "SHAPES", ["shape_id", "shape_pt_lat", "shape_pt_lon", "shape_pt_sequence"])
    lines = []
    if len(sh):
        sh["lat"] = pd.to_numeric(sh.shape_pt_lat, errors="coerce")
        sh["lon"] = pd.to_numeric(sh.shape_pt_lon, errors="coerce")
        sh["seq"] = pd.to_numeric(sh.shape_pt_sequence, errors="coerce")
        sh = sh.dropna(subset=["lat", "lon", "seq"])
        sh = sh[in_metro(sh.lon, sh.lat)]
        sh = sh.sort_values(["shape_id", "seq"], kind="stable")
        x, y = tr.transform(sh.lon.values, sh.lat.values)
        sh["x"], sh["y"] = x, y
        sheavy = trips.groupby("shape_id").heavy.any().to_dict()
        seen = set()
        for sid, g in sh.groupby("shape_id", sort=False):
            if len(g) < 2:
                continue
            xy = np.column_stack([g.x.values, g.y.values])
            geom = shapely.simplify(shapely.LineString(xy), 5.0)
            xy = np.asarray(geom.coords)
            key = tuple(np.round(xy, -1).ravel())   # 10 m
            if key in seen:
                continue
            seen.add(key)
            lines.append((bool(sheavy.get(sid, False)), xy))
    else:
        st = read_table(feed, "STOP_TIMES", ["trip_id", "stop_id", "stop_sequence"])
        st["seq"] = pd.to_numeric(st.stop_sequence, errors="coerce")
        st = st.dropna(subset=["seq"]).sort_values(["trip_id", "seq"], kind="stable")
        nxt = st.shift(-1)
        same = (st.trip_id.values == nxt.trip_id.values)
        pairs = pd.DataFrame({"trip_id": st.trip_id.values[same],
                              "a": st.stop_id.values[same], "b": nxt.stop_id.values[same]})
        pairs = pairs[pairs.a != pairs.b]
        pairs["heavy"] = pairs.trip_id.map(dict(zip(trips.trip_id, trips.heavy))).fillna(False)
        a, b = pairs.a.values.astype(str), pairs.b.values.astype(str)
        swap = a > b
        lo, hi = np.where(swap, b, a), np.where(swap, a, b)
        pairs["a"], pairs["b"] = lo, hi
        pairs = pairs.groupby(["a", "b"], as_index=False).heavy.any()
        s = stops_lonlat(feed)
        s = s[in_metro(s.lon, s.lat)]
        x, y = tr.transform(s.lon.values, s.lat.values)
        pos = dict(zip(s.stop_id, zip(x, y)))
        for a, b, h in zip(pairs.a, pairs.b, pairs.heavy):
            if a in pos and b in pos:
                lines.append((bool(h), np.array([pos[a], pos[b]])))
    with open(cpath, "wb") as f:
        pickle.dump(lines, f)
    return lines


# ---------------------------------------------------------------- the rail core on the tracks

RFN_OPEN = ("EXPLOITE", "S9A3")      # lines of SNCF Reseau in service, or in works
DIAG = []                            # the pairs drawn straight, for inspection
GRID = 300.0                         # m: the cells on which the trips of every path add up


def stop_pairs(feeds, route_types):
    """The pairs of consecutive stops of the trips of the given route types, unordered, with
    their number of trips; the stops in Lambert-93; the number of passages."""
    tr = to_l93()
    pairs, stop_xy, total = {}, {}, 0
    for feed in feeds:
        st = read_table(feed, "STOP_TIMES", ["trip_id", "stop_id", "stop_sequence"])
        routes = read_table(feed, "ROUTES", ["route_id", "route_type"])
        trips = read_table(feed, "TRIPS", ["trip_id", "route_id"])
        keep = set(routes.route_id[routes.route_type.astype(str).isin(route_types)])
        st = st[st.trip_id.isin(set(trips.trip_id[trips.route_id.isin(keep)]))].copy()
        st["seq"] = pd.to_numeric(st.stop_sequence, errors="coerce")
        st = st.dropna(subset=["seq"]).sort_values(["trip_id", "seq"], kind="stable")
        nxt = st.shift(-1)
        same = st.trip_id.values == nxt.trip_id.values
        a = feed + "/" + st.stop_id.values[same].astype(str)
        b = feed + "/" + nxt.stop_id.values[same].astype(str)
        swap = a > b
        df = pd.DataFrame({"a": np.where(swap, b, a), "b": np.where(swap, a, b)})
        df = df[df.a != df.b]
        for (u, v), c in df.value_counts().items():
            pairs[(u, v)] = pairs.get((u, v), 0) + c
        total += df.shape[0]
        s = stops_lonlat(feed)
        x, y = tr.transform(s.lon.values, s.lat.values)
        stop_xy.update(zip(feed + "/" + s.stop_id.astype(str), zip(x, y)))
    pairs = {k: c for k, c in pairs.items() if k[0] in stop_xy and k[1] in stop_xy}
    return pairs, stop_xy, total


def accumulate(acc, xy, c):
    """Add c trips to the cells (GRID) that the path xy crosses, cell to cell."""
    if len(xy) < 2:
        return
    p = np.asarray(shapely.segmentize(shapely.LineString(xy), GRID / 2).coords)
    cells = np.floor(p / GRID).astype(np.int64)
    keep = np.ones(len(cells), bool)
    keep[1:] = np.any(cells[1:] != cells[:-1], axis=1)
    cells = cells[keep]
    for a, b in zip(map(tuple, cells[:-1]), map(tuple, cells[1:])):
        e = (a, b) if a <= b else (b, a)
        acc[e] = acc.get(e, 0) + c


def build_graph(lines, tolerance, stitch_ends=0.0, stitch_cross=0.0):
    """A graph of the vertices of lines (Lambert-93), simplified to tolerance; vertices
    closer than 1 m are one node; the ends of a line are joined to the nearest node of another
    line within stitch_ends, and nodes of two lines within stitch_cross are joined."""
    from scipy.sparse import coo_matrix
    from scipy.spatial import cKDTree
    coords, line_of, starts = [], [], []
    n = 0
    for li, geom in enumerate(lines):
        xy = np.asarray(shapely.simplify(geom, tolerance).coords)[:, :2]
        if len(xy) < 2:
            continue
        coords.append(xy)
        line_of.append(np.full(len(xy), li))
        starts.append(n)
        n += len(xy)
    raw = np.vstack(coords)
    line_of = np.concatenate(line_of)
    key, node = np.unique(np.round(raw).astype(np.int64), axis=0, return_inverse=True)
    node = node.ravel()
    xy = key.astype(float)
    first = np.array(starts)
    last = np.concatenate([first[1:], [n]]) - 1
    inner = np.ones(n, bool)
    inner[last] = False
    edges = [np.column_stack([node[:-1][inner[:-1]], node[1:][inner[:-1]]])]
    tree = cKDTree(xy)
    extra = []
    if stitch_ends:
        for v in np.concatenate([first, last]):
            for w in tree.query_ball_point(raw[v], stitch_ends):
                extra.append((node[v], w))
    if stitch_cross:
        extra += list(tree.query_pairs(stitch_cross))
    if extra:
        edges.append(np.array(extra))
    edges = np.vstack(edges)
    edges = edges[edges[:, 0] != edges[:, 1]]
    w = np.hypot(*(xy[edges[:, 0]] - xy[edges[:, 1]]).T) + 1e-3
    graph = coo_matrix((np.concatenate([w, w]),
                        (np.concatenate([edges[:, 0], edges[:, 1]]),
                         np.concatenate([edges[:, 1], edges[:, 0]]))),
                       shape=(len(xy), len(xy))).tocsr()
    return xy, graph, tree


def route(graph_xy, graph, tree, todo, snap_max, acc):
    """Route the pairs todo [(p, q, c)] (Lambert-93) by the shortest path between the nodes
    nearest to their stops; add their trips to acc. Returns the pairs not routed: a stop more
    than snap_max from the graph, or a path longer than 1.6 times the straight line + 15 km."""
    from scipy.sparse.csgraph import dijkstra
    if not todo:
        return []
    ends = np.array([p for p, _, _ in todo] + [q for _, q, _ in todo])
    dist, near = tree.query(ends)
    m = len(todo)
    by_origin, failed = {}, []
    for k, (p, q, c) in enumerate(todo):
        if dist[k] > snap_max or dist[m + k] > snap_max:
            failed.append((p, q, c))
        elif near[k] == near[m + k]:
            accumulate(acc, np.array([p, q]), c)
        else:
            by_origin.setdefault(near[k], []).append((near[m + k], p, q, c))
    origins = sorted(by_origin)
    batch_size = max(1, int(4e7 // len(graph_xy)))
    for i in range(0, len(origins), batch_size):
        batch = origins[i:i + batch_size]
        limit = max(1.6 * np.hypot(*np.subtract(p, q)) + 15 * KM
                    for o in batch for _, p, q, _ in by_origin[o])
        dmat, pred = dijkstra(graph, indices=batch, limit=limit, return_predecessors=True)
        for row, o in enumerate(batch):
            for t, p, q, c in by_origin[o]:
                d = np.hypot(*np.subtract(p, q))
                if not np.isfinite(dmat[row, t]) or dmat[row, t] > 1.6 * d + 15 * KM:
                    failed.append((p, q, c))
                    continue
                path = [t]
                while path[-1] != o:
                    path.append(pred[row, path[-1]])
                accumulate(acc, np.vstack([q, graph_xy[path], p]), c)
    return failed


def trainnomade():
    """The traces of Train Nomade: {(uic, uic): Lambert-93 path}, and the stations
    {uic: Lambert-93 point} (the ends of the traces)."""
    tn = gpd.read_file(os.path.join(SRC, "trainnomade-traces.geojson")).to_crs(L93)
    traces, stations = {}, {}
    for a, b, g in zip(tn.code_uic_a.astype(str), tn.code_uic_b.astype(str), tn.geometry):
        xy = np.asarray(g.coords)[:, :2]
        traces[(a, b)] = xy
        traces[(b, a)] = xy[::-1]
        stations.setdefault(a, xy[0])
        stations.setdefault(b, xy[-1])
    return traces, stations


def rail_on_tracks(feeds):
    """The rail trips (route type 2) of the feeds on the tracks: {cell edge: trips}, and the
    passages by source.

    A pair of consecutive stations takes the trace of Train Nomade between them (fastest path
    on the tracks of OpenStreetMap, France and the lines to the neighbouring countries); a pair
    without a trace (Transilien, Trenitalia between stations that the SNCF trains do not link
    in that order) is routed on the open lines of SNCF Reseau; a pair still without a path is
    drawn straight when shorter than 30 km (the RER on the lines of the RATP), and left out
    otherwise (a long straight line would cross the map: links between two stations abroad,
    a few long links). The trips of every path are added up on a grid of GRID m. Cached."""
    import re
    cpath = os.path.join(CACHE, "rail-%s.pkl" % "-".join(feeds))
    if os.path.exists(cpath):
        with open(cpath, "rb") as f:
            return pickle.load(f)
    pairs, stop_xy, total = stop_pairs(feeds, ("2",))
    traces, stations = trainnomade()
    from scipy.spatial import cKDTree
    codes = sorted(stations)
    stree = cKDTree(np.array([stations[c] for c in codes]))

    def uic(stop):
        m = re.search(r"(\d{8})$", stop)
        if m and m.group(1) in stations:
            return m.group(1)
        d, k = stree.query(stop_xy[stop])
        return codes[k] if d <= 800 else None

    acc, todo = {}, []
    passages = {"trace": 0, "tracks": 0, "straight": 0, "left out": 0}
    for (u, v), c in pairs.items():
        a, b = uic(u), uic(v)
        if a and b and (a, b) in traces:
            accumulate(acc, traces[(a, b)], c)
            passages["trace"] += c
        else:
            todo.append((np.asarray(stop_xy[u]), np.asarray(stop_xy[v]), c))
    rfn = gpd.read_file(os.path.join(SRC, "rfn-formes.geojson"))
    rfn = rfn[rfn.mnemo.isin(RFN_OPEN)].to_crs(L93)
    gxy, graph, tree = build_graph(rfn.geometry, 20.0, stitch_ends=1000.0, stitch_cross=25.0)
    failed = route(gxy, graph, tree, todo, 1500.0, acc)
    passages["tracks"] = sum(c for _, _, c in todo) - sum(c for _, _, c in failed)
    for p, q, c in failed:
        DIAG.append((p, q, c))
        if np.hypot(*np.subtract(p, q)) < 30 * KM:
            accumulate(acc, np.array([p, q]), c)
            passages["straight"] += c
        else:
            passages["left out"] += c
    out = (acc, passages, total)
    os.makedirs(CACHE, exist_ok=True)
    with open(cpath, "wb") as f:
        pickle.dump(out, f)
    return out


ROUTE500_SHP = "route500/TRONCON_ROUTE.shp"


def coaches_on_roads(feeds):
    """The coach trips (route type 3) of the feeds on the roads of ROUTE 500 (IGN): every
    pair of consecutive stops routed by the shortest path; a pair without one is drawn
    straight. {cell edge: trips}, passages by source, passages. Cached."""
    cpath = os.path.join(CACHE, "coach-%s.pkl" % "-".join(feeds))
    if os.path.exists(cpath):
        with open(cpath, "rb") as f:
            return pickle.load(f)
    pairs, stop_xy, total = stop_pairs(feeds, ("3", "200", "202", "204", "700"))
    roads = gpd.read_file(os.path.join(SRC, ROUTE500_SHP), encoding="latin1", columns=["ETAT"])
    gxy, graph, tree = build_graph(roads.geometry, 50.0)
    acc = {}
    todo = [(np.asarray(stop_xy[u]), np.asarray(stop_xy[v]), c) for (u, v), c in pairs.items()]
    failed = route(gxy, graph, tree, todo, 3000.0, acc)
    straight = 0
    for p, q, c in failed:
        accumulate(acc, np.array([p, q]), c)
        straight += c
    out = (acc, {"roads": total - straight, "straight": straight}, total)
    os.makedirs(CACHE, exist_ok=True)
    with open(cpath, "wb") as f:
        pickle.dump(out, f)
    return out


RAIL_CLASSES = [(1, 0.2), (50, 0.45), (200, 0.75), (800, 1.1)]   # trips -> line width (pt)
RAIL_TRACK = "#5b5650"
COACH = "#2f6f8f"


def draw_flows(ax, acc, color, scale=1.0, zorder=4):
    for i, (lo, lw) in enumerate(RAIL_CLASSES):
        hi = RAIL_CLASSES[i + 1][0] if i + 1 < len(RAIL_CLASSES) else float("inf")
        part = [((np.array(a) + 0.5) * GRID, (np.array(b) + 0.5) * GRID)
                for (a, b), c in acc.items() if lo <= c < hi]
        if part:
            ax.add_collection(LineCollection(part, colors=color, linewidths=lw * scale,
                                             zorder=zorder + i * 0.01, capstyle="round"))


def draw_rail(ax, feeds, scale=1.0, zorder=4):
    acc, passages, total = rail_on_tracks(feeds)
    print("rail core, %d passages between consecutive stops: %s" % (total, passages))
    draw_flows(ax, acc, RAIL_TRACK, scale, zorder)


def draw_coaches(ax, feeds, scale=1.0, zorder=4.5):
    acc, passages, total = coaches_on_roads(feeds)
    print("coaches of the rail core, %d passages between consecutive stops: %s" % (total, passages))
    draw_flows(ax, acc, COACH, scale, zorder)


def scales():
    with open(os.path.join(WL, "scales.csv"), newline="", encoding="utf-8") as f:
        return {(r["series"], r["scale"]): r for r in csv.DictReader(f)}


def region_scale(sc):
    """The scale of the cities series that is the regional aggregate: (number, row)."""
    return next((k[1], r) for k, r in sc.items() if k[0] == "cities" and "regional" in r["label"])


def territory_scale(sc):
    """The scale of the cities series that is the whole territory: (number, row)."""
    return next((k[1], r) for k, r in sc.items() if k[0] == "cities" and "territory" in r["label"])


def city_scales(sc):
    """The cities of the cities series, {feed: (number, row)}."""
    skip = {region_scale(sc)[0], territory_scale(sc)[0]}
    return {r["feeds"]: (k[1], r) for k, r in sc.items() if k[0] == "cities" and k[1] not in skip}


# ---------------------------------------------------------------- boundaries


def boundaries():
    dep = gpd.read_file(os.path.join(SRC, "departements.geojson")).to_crs(L93)
    reg = gpd.read_file(os.path.join(SRC, "regions.geojson")).to_crs(L93)
    world = gpd.read_file("zip://" + os.path.join(SRC, "ne_10m_admin_0_countries.zip"))
    return dep, reg, world


def draw_base(ax, reg, world, extent, labels=True):
    x0, x1, y0, y1 = extent
    frame = box(x0 - 200 * KM, y0 - 200 * KM, x1 + 200 * KM, y1 + 200 * KM)
    ax.add_patch(Rectangle((x0, y0), x1 - x0, y1 - y0, facecolor=SEA, edgecolor="none", zorder=0))
    nb = world[world.ADM0_A3 != "FRA"].to_crs(L93).clip(frame)
    nb.plot(ax=ax, color=NEIGHBOUR, edgecolor="white", linewidth=0.4, zorder=1)
    reg.plot(ax=ax, color=LAND, edgecolor=REGION_EDGE, linewidth=0.6, zorder=2)
    reg.dissolve().boundary.plot(ax=ax, color=SEA_EDGE, linewidth=0.4, zorder=2.1)
    if labels:
        for name, (x, y) in {"UNITED KINGDOM": (250, 7330), "BELGIUM": (800, 7080),
                             "GERMANY": (1150, 6950), "SWITZERLAND": (1110, 6790),
                             "ITALY": (1320, 6250), "SPAIN": (300, 6050),
                             "Atlantic Ocean": (-20, 6540), "Mediterranean Sea": (760, 6160),
                             "English Channel": (330, 7020)}.items():
            if not (x0 < x * KM < x1 and y0 < y * KM < y1):
                continue
            sea = name[0].islower() or " " in name and name[1].islower()
            ax.text(x * KM, y * KM, spaced(name) if not sea else name, ha="center", va="center",
                    fontsize=5.5, color=SEA_EDGE if sea else NEIGHBOUR_TEXT,
                    style="italic" if sea else "normal", zorder=3)
    ax.set_xlim(x0, x1)
    ax.set_ylim(y0, y1)
    ax.set_aspect("equal")
    ax.set_axis_off()


def spaced(s):
    return " ".join(s)


def draw_lines(ax, lines, transform=None, heavy_lw=0.6, bus_lw=0.3, heavy_c=NET_HEAVY,
               bus_c=NET_BUS, zorder=5, clip=None, alpha=1.0):
    segs = {True: [], False: []}
    for h, xy in lines:
        segs[h].append(transform(xy) if transform else xy)
    out = []
    for h in (False, True):
        if not segs[h]:
            continue
        lc = LineCollection(segs[h], colors=heavy_c if h else bus_c,
                            linewidths=heavy_lw if h else bus_lw, zorder=zorder + (0.1 if h else 0),
                            alpha=alpha, capstyle="round", joinstyle="round")
        ax.add_collection(lc)
        if clip is not None:
            lc.set_clip_path(clip)
        out.append(lc)
    return out


def scalebar(ax, x, y, length_km, label=None, lw=0.8):
    L = length_km * KM
    ax.plot([x, x + L], [y, y], color=INK, lw=lw, solid_capstyle="butt", zorder=20)
    for xx in (x, x + L):
        ax.plot([xx, xx], [y, y + 0.012 * (ax.get_ylim()[1] - ax.get_ylim()[0])], color=INK, lw=lw,
                zorder=20)
    ax.text(x + L / 2, y + 0.018 * (ax.get_ylim()[1] - ax.get_ylim()[0]), label or "%d km" % length_km,
            ha="center", va="bottom", fontsize=6, zorder=20)


SOURCES = ("Data: GTFS feeds of transport.data.gouv.fr, snapshot of 2026-11-28\n"
           "(ODbL, Licence Ouverte; Île-de-France Mobilités and TCL under the Licence Mobilités).\n"
           "Lines of Lyon: SYTRAL Mobilités (Licence Ouverte 2.0).\n"
           "Tracks: Train Nomade (from OpenStreetMap), SNCF Réseau (ODbL). Boundaries: IGN ADMIN EXPRESS, "
           "Natural Earth. Lambert-93.")


def sig2(n):
    """A count with two significant digits: 20507 -> 21k, 614707 -> 610k, 3999886 -> 4.0M."""
    for unit, div in (("M", 1e6), ("k", 1e3), ("", 1)):
        if float("%.2g" % n) >= div:
            v = float("%.2g" % (n / div))
            return ("%.1f" % v if v < 10 else "%d" % v) + unit if unit else "%d" % n
    return "0"


_ROWS = None


def table_rows(feed, table):
    """Rows of a table of a feed: stats.csv, or the archive of a feed not normalised."""
    global _ROWS
    if _ROWS is None:
        st = pd.read_csv(os.path.join(WL, "stats.csv"))
        _ROWS = {(f, t): int(r) for f, t, r in zip(st.feed, st.table, st.rows)}
    if (feed, table) not in _ROWS:
        with zipfile.ZipFile(os.path.join(ZIPS, feed + ".zip")) as z:
            members = {os.path.basename(m).lower(): m for m in z.namelist()}
            m = members.get(table.lower() + ".txt")
            _ROWS[(feed, table)] = 0 if m is None else max(0, sum(1 for _ in z.open(m)) - 1)
    return _ROWS[(feed, table)]


def size_line(feed):
    st, sh = table_rows(feed, "STOP_TIMES"), table_rows(feed, "SHAPES")
    return "%s stop times · %s" % (sig2(st), "%s shape points" % sig2(sh) if sh else "no shapes")

# ---------------------------------------------------------------- labels of the countries and seas

NEIGHBOURS = ("GBR", "BEL", "LUX", "DEU", "CHE", "ITA", "ESP", "NLD", "AND")
# the part of the frame (Lambert-93, km) in which each sea is named
SEAS = {"Atlantic Ocean": (-300, 6050, 230, 6900), "Mediterranean Sea": (480, 5960, 1420, 6270),
        "English Channel": (-120, 6860, 640, 7150)}
LABEL_GREY = "#8f8b84"


def _text_box(fig, ax, t, pad=4 * KM):
    """The box of a text artist, in data coordinates, with a margin."""
    bb = t.get_window_extent(renderer=fig.canvas.get_renderer())
    (x0, y0), (x1, y1) = ax.transData.inverted().transform([(bb.x0, bb.y0), (bb.x1, bb.y1)])
    return box(x0 - pad, y0 - pad, x1 + pad, y1 + pad)


def place_labels(fig, ax, world, extent, avoid):
    """Names of the neighbouring countries and of the seas, each at the visual centre (the pole of
    inaccessibility) of the part of its area inside the frame that no circle, leader, label or
    French land takes; a name that does not fit there is left out. Small, grey, italic."""
    from shapely.ops import polylabel
    x0, x1, y0, y1 = extent
    frame = box(x0 + 8 * KM, y0 + 8 * KM, x1 - 8 * KM, y1 - 8 * KM)
    fig.canvas.draw()
    taken = list(avoid) + [_text_box(fig, ax, t) for t in ax.texts if t.get_visible() and t.get_text().strip()]
    taken = shapely.union_all([g.buffer(6 * KM) for g in taken])
    land = world.to_crs(L93).clip(box(x0 - 200 * KM, y0 - 200 * KM, x1 + 200 * KM, y1 + 200 * KM))

    def put(area, name, color, size):
        free = area.intersection(frame).difference(taken)
        if free.is_empty:
            return None
        parts = sorted(getattr(free, "geoms", [free]), key=lambda g: -g.area)
        for part in parts[:3]:
            if part.area < (40 * KM) ** 2:
                break
            c = polylabel(part, tolerance=2 * KM)
            t = ax.text(c.x, c.y, name, ha="center", va="center", fontsize=size, style="italic", color=color,
                        zorder=3)
            if part.buffer(1 * KM).contains(_text_box(fig, ax, t, pad=1.5 * KM)):
                return t
            t.remove()
        return None

    for code in NEIGHBOURS:
        g = land[land.ADM0_A3 == code]
        if len(g):
            t = put(shapely.union_all(list(g.geometry)), g.NAME_EN.iloc[0], LABEL_GREY, 5.2)
            if t is not None:
                taken = taken.union(_text_box(fig, ax, t))
    sea = frame.difference(shapely.union_all(list(land.geometry)))
    for name, (a, b, c, d) in SEAS.items():
        t = put(sea.intersection(box(a * KM, b * KM, c * KM, d * KM)), name, SEA_EDGE, 5.2)
        if t is not None:
            taken = taken.union(_text_box(fig, ax, t))


# ---------------------------------------------------------------- labels of the cities

SIDES = ("right", "left", "above", "below")


def label_anchor(side, px, py, r):
    """(x, y, ha) of the first line of the label block of a circle at (px, py) of radius r."""
    gap, line = 14 * KM, 25 * KM
    if side == "below":
        return px, py - r - gap - 6 * KM, "center"
    if side == "above":
        return px, py + r + gap + 1.8 * line + 2 * KM, "center"
    if side == "left":
        return px - r - gap, py + 8 * KM, "right"
    return px + r + gap, py + 8 * KM, "left"


def choose_place(candidates, taken, frame):
    """The first candidate (side, box) whose box lies inside the frame and meets nothing taken;
    None when every candidate collides."""
    for side, b in candidates:
        if frame.contains(b) and not b.intersects(taken):
            return side, b
    return None


def place_city_labels(fig, ax, labels, avoid, extent):
    """The label block of every city (name, network, inhabitants, size), on the side of its circle
    that it prefers when the block meets no other block, circle, leader, legend or text there, else
    on the first free side. Returns the boxes of the blocks."""
    x0, x1, y0, y1 = extent
    frame = box(x0 + 4 * KM, y0 + 4 * KM, x1 - 4 * KM, y1 - 4 * KM)
    fig.canvas.draw()
    taken = shapely.union_all(list(avoid) + [_text_box(fig, ax, t, pad=2 * KM) for t in ax.texts
                                             if t.get_visible() and t.get_text().strip()])
    blocks = []
    for lab in labels:
        sides = [lab["prefer"]] + [x for x in SIDES if x != lab["prefer"]]
        tried = []
        for side in sides:
            arts = draw_label_block(ax, lab["lines"], *label_anchor(side, lab["px"], lab["py"], lab["r"]))
            b = shapely.union_all([_text_box(fig, ax, t, pad=3 * KM) for t in arts])
            tried.append((side, b, arts))
            if choose_place([(side, b)], taken, frame):
                break
            for t in arts:
                t.remove()
        else:
            side, b, arts = tried[0]       # no free side: the preferred one, which check_overlaps reports
            arts = draw_label_block(ax, lab["lines"], *label_anchor(side, lab["px"], lab["py"], lab["r"]))
        taken = taken.union(b)
        blocks.append(b)
    return blocks


def draw_label_block(ax, lines, tx, ty, ha):
    line = 25 * KM
    name, sub, size = lines
    return [ax.text(tx, ty, name, fontsize=8, fontweight="bold", color=LOUPE_EDGE, ha=ha, va="center", zorder=12,
                    path_effects=HALO),
            ax.text(tx, ty - line, sub, fontsize=5.8, color=INK, ha=ha, va="center", zorder=12, path_effects=HALO),
            ax.text(tx, ty - 1.8 * line, size, fontsize=5.8, color=INK, ha=ha, va="center", zorder=12,
                    path_effects=HALO)]


def overlaps(blocks, others=()):
    """The pairs (i, j) of label blocks that meet, and (i, 'other k') for a block that meets one of
    the other shapes (circles, leaders)."""
    out = []
    for i, a in enumerate(blocks):
        for j in range(i + 1, len(blocks)):
            if a.intersects(blocks[j]):
                out.append((i, j))
        for k, o in enumerate(others):
            if a.intersects(o):
                out.append((i, "other %d" % k))
    return out


def check_overlaps(blocks, others):
    bad = overlaps(blocks, others)
    if bad:
        raise AssertionError("label blocks of the cities overlap: %s" % bad)


# ---------------------------------------------------------------- inhabitants (optional)

POPULATION_SOURCE = ("Cerema, Liste et composition des autorités organisatrices de la mobilité "
                     "(population of the territory of the transport authority), ODbL")
_POP = None


def population():
    """{feed: inhabitants} from snapshot/population.csv when it exists; {} otherwise."""
    global _POP
    if _POP is None:
        _POP = {}
        p = os.path.join(WL, "population.csv")
        if os.path.exists(p):
            with open(p, newline="", encoding="utf-8") as f:
                for r in csv.DictReader(f):
                    if r.get("population"):
                        _POP[r["feed"]] = int(float(r["population"]))
    return _POP


# ---------------------------------------------------------------- figure 1: cities

# Cities of the cities series: centre (lon, lat) of the magnified view, radius of the view
# (km), centre of the circle on the map (Lambert-93, km), side of the label.
CITIES = {
    "r83962": dict(centre=(9.4475, 42.6970), radius=7, at=(1090, 6155), label="left"),      # Bastia
    "r82352": dict(centre=(-0.4590, 46.3230), radius=10, at=(210, 6440), label="below"),    # Niort
    "r81023": dict(centre=(4.3870, 45.4400), radius=12, at=(1150, 6430), label="below"),    # Saint-Étienne
    "r81678": dict(centre=(1.4440, 43.6040), radius=15, at=(455, 6125), label="right"),     # Toulouse
    "r83281": dict(centre=(-1.6780, 48.1110), radius=14, at=(10, 6860), label="above"),     # Rennes
    "tcl": dict(centre=(4.8400, 45.7600), radius=12, at=(1150, 6610), label="above"),       # Lyon
    "r80921": dict(centre=(2.3480, 48.8560), radius=30, at=(560, 7210), label="left"),      # Paris
}
LOUPE_R = 72 * KM      # radius of a magnifying circle on the map
PARIS_R = 100 * KM


def short_label(row):
    """'Bastia (Via Bastia)' -> ('BASTIA', 'Via Bastia')."""
    label = row["label"]
    if "(" in label:
        city, net = label.split("(", 1)
        return city.strip(), net.rstrip(")").strip()
    return label, ""


def fig_cities(dpi, coaches=False):
    dep, reg, world = boundaries()
    sc = scales()
    tr = to_l93()
    extent = (-300 * KM, 1420 * KM, 5960 * KM, 7360 * KM)
    w = 6.3
    h = w * (extent[3] - extent[2]) / (extent[1] - extent[0])
    fig = plt.figure(figsize=(w, h))
    ax = fig.add_axes([0, 0, 1, 1])
    draw_base(ax, reg, world, extent, labels=False)
    avoid = [reg.dissolve().geometry.iloc[0]]

    # the regional aggregate (7), in place
    ara = reg[reg.code == "84"]
    ara.plot(ax=ax, color=ARA_FILL, edgecolor=REGION_EDGE, linewidth=0.6, zorder=2.2)
    ara_lines = [(h, np.asarray(shapely.simplify(shapely.LineString(xy), 150.0).coords))
                 for h, xy in network(region_scale(sc)[1]["feeds"])]
    draw_lines(ax, ara_lines, heavy_lw=0.25, bus_lw=0.15, heavy_c=ARA_LINE, bus_c=ARA_LINE,
               zorder=3, alpha=0.8)
    cx, cy = ara.geometry.iloc[0].representative_point().coords[0]
    cx, cy = 690 * KM, cy - 10 * KM
    ax.text(cx - 40 * KM, cy - 95 * KM, region_scale(sc)[0], fontsize=9, fontweight="bold", color=LOUPE_EDGE,
            ha="right", va="center", zorder=12, path_effects=HALO)
    ax.text(cx - 34 * KM, cy - 95 * KM, spaced("AUVERGNE-RHÔNE-ALPES"), fontsize=6, color=REGION_LABEL,
            ha="left", va="center", zorder=12, bbox=REGION_BOX)
    ara_sub = "regional aggregate (shapes)"
    ara_pop = population().get(region_scale(sc)[1]["feeds"])
    if ara_pop:
        ara_sub += " · %s inhabitants" % sig2(ara_pop)
    ax.text(cx - 34 * KM, cy - 113 * KM, ara_sub, fontsize=5.5,
            style="italic", color=REGION_LABEL, ha="left", va="center", zorder=12, bbox=REGION_BOX)

    # 3 (rail series): the rail core, on the tracks
    draw_rail(ax, sc[("rail", "3")]["feeds"].split())
    if coaches:
        draw_coaches(ax, sc[("rail", "3")]["feeds"].split())

    # 1..8: the cities, magnified (their labels are placed once everything else is drawn)
    labels = []
    for feed, spec in CITIES.items():
        k, row = city_scales(sc)[feed]
        lon, lat = spec["centre"]
        x, y = tr.transform(lon, lat)
        R = spec["radius"] * KM
        r = PARIS_R if feed == "r80921" else LOUPE_R
        px, py = spec["at"][0] * KM, spec["at"][1] * KM
        s = r / R

        def T(xy, x=x, y=y, s=s, px=px, py=py):
            return (xy - (x, y)) * s + (px, py)

        # leader from the true place to the circle
        d = np.hypot(px - x, py - y)
        ex, ey = px - (px - x) * r / d, py - (py - y) * r / d
        ax.plot([x, ex], [y, ey], color=LOUPE_EDGE, lw=0.5, zorder=8)
        avoid += [shapely.Point(px, py).buffer(r), shapely.LineString([(x, y), (ex, ey)])]
        ax.add_patch(Circle((x, y), R, facecolor="none", edgecolor=LOUPE_EDGE, lw=0.5, zorder=8))

        disk = Circle((px, py), r, facecolor=SEA, edgecolor="none", zorder=9)
        ax.add_patch(disk)
        # land inside the circle: the departments near the city
        near = dep[dep.intersects(box(x - R * 1.2, y - R * 1.2, x + R * 1.2, y + R * 1.2))]
        for geom in near.geometry:
            g = shapely.affinity.affine_transform(geom, [s, 0, 0, s, px - s * x, py - s * y])
            gs = gpd.GeoSeries([g])
            for coll in gs.plot(ax=ax, color=LOUPE_LAND, edgecolor="#e2d6bd", linewidth=0.3,
                                zorder=9.1).collections[-1:]:
                coll.set_clip_path(disk)
        dense = feed in ("tcl", "r80921")
        draw_lines(ax, city_lines(row["feeds"])[0], transform=T, heavy_lw=0.45 if dense else 0.55,
                   bus_lw=0.1 if dense else 0.22, zorder=10, clip=disk)
        ax.add_patch(Circle((px, py), r, facecolor="none", edgecolor=LOUPE_EDGE, lw=1.0, zorder=11))

        city, net = short_label(row)
        sub = "%s · Ø %d km" % (net, 2 * spec["radius"])
        pop = population().get(row["feeds"])
        if pop:
            sub += " · %s inhabitants" % sig2(pop)
        labels.append(dict(lines=("%s  %s" % (k, city.upper()), sub, size_line(row["feeds"])),
                           px=px, py=py, r=r, prefer=spec["label"]))

    # legend
    lx, ly = -280 * KM, 6215 * KM
    items = [("line", NET_HEAVY, 1.0, "tram, metro, rail (shapes)"),
             ("line", NET_BUS, 0.6, "bus, coach (shapes)"),
             ("rail", RAIL_TRACK, 0, "rail core (3), trains on the tracks;\nwidth: 1-49, 50-199, 200-799, 800+ trips"),
             ("line", ARA_LINE, 0.8, "Auvergne-Rhône-Alpes (%s)" % region_scale(sc)[0]),
             ("circle", LOUPE_EDGE, 0.8, "area magnified in the circle")]
    if coaches:
        items.insert(3, ("rail", COACH, 0, "coaches of the rail core, on the roads"))
        ly += 30 * KM
    ax.text(lx, ly + 22 * KM, "The cities series, the rail core and the region", fontsize=6.5,
            fontweight="bold", va="bottom", zorder=20)
    yy, prev = ly + 30 * KM, 0
    for i, (kind, c, lw, text) in enumerate(items):
        cur = text.count("\n")
        yy -= 30 * KM + 6 * KM * (prev + cur)
        prev = cur
        if kind == "line":
            ax.plot([lx, lx + 40 * KM], [yy, yy], color=c, lw=lw, zorder=20)
        elif kind == "rail":
            for j, (_, w) in enumerate(RAIL_CLASSES):
                ax.plot([lx + j * 10 * KM, lx + j * 10 * KM + 8 * KM], [yy, yy], color=c, lw=w,
                        zorder=20, solid_capstyle="butt")
        else:
            ax.add_patch(Circle((lx + 20 * KM, yy), 11 * KM, facecolor="none", edgecolor=c, lw=lw,
                                zorder=20))
        ax.text(lx + 50 * KM, yy, text, fontsize=5.8, va="center", zorder=20, linespacing=0.95)
    scalebar(ax, lx, 6010 * KM, 200)
    sources = SOURCES + ("\nRoads: IGN ROUTE 500, 2021 (Licence Ouverte)." if coaches else "")
    if population():
        sources += "\nInhabitants: %s." % POPULATION_SOURCE
    ax.text(1410 * KM, 5968 * KM, sources,
            fontsize=4.8, color="#6b6b6b", ha="right", va="bottom", zorder=20, linespacing=1.0)
    blocks = place_city_labels(fig, ax, labels, avoid[1:], extent)     # avoid[0] is the land of France
    check_overlaps(blocks, avoid[1:])
    place_labels(fig, ax, world, extent, avoid + blocks)
    out = os.path.join(OUT, "scales-cities-coaches.png" if coaches else "scales-cities.png")
    fig.savefig(out, dpi=dpi)
    plt.close(fig)
    print("wrote", out)


# ---------------------------------------------------------------- figure 2: territory

# Overseas insets: name, lon/lat box, local CRS.
OVERSEAS = [
    ("Guadeloupe", (-61.85, 15.82, -61.0, 16.55), "EPSG:5490"),
    ("Martinique", (-61.25, 14.38, -60.78, 14.9), "EPSG:5490"),
    ("French Guiana", (-54.6, 2.1, -51.6, 5.8), "EPSG:2972"),
    ("La Réunion", (55.2, -21.4, 55.85, -20.85), "EPSG:2975"),
    ("Mayotte", (45.0, -13.02, 45.32, -12.62), "EPSG:4471"),
    ("New Caledonia", (163.5, -22.8, 168.2, -19.5), "EPSG:3163"),
]


def feed_stops(feeds):
    """All stops of the feeds, lon/lat, with their feed; and per feed its median stop."""
    rows = []
    for f in feeds:
        s = stops_lonlat(f)
        s = s[s.location_type.fillna("0").isin(["0", ""])] if "location_type" in s else s
        rows.append(pd.DataFrame({"feed": f, "lon": s.lon.values, "lat": s.lat.values}))
    return pd.concat(rows, ignore_index=True)


def where(lon, lat):
    if in_metro(lon, lat):
        return "metro"
    for name, (a, b, c, d), _ in OVERSEAS:
        if a < lon < c and b < lat < d:
            return name
    return None


def fig_territory(dpi):
    dep, reg, world = boundaries()
    sc = scales()
    terr = territory_scale(sc)[1]["feeds"].split()
    k100 = sc[("k", "100")]["feeds"].split()
    rank = {f: i for i, f in enumerate(k100)}
    cache = os.path.join(CACHE, "stops-territory-k.pkl")
    if os.path.exists(cache):
        st = pd.read_pickle(cache)
    else:
        st = feed_stops(sorted(set(terr) | set(k100)))
        os.makedirs(CACHE, exist_ok=True)
        st.to_pickle(cache)
    st["where"] = [where(a, b) for a, b in zip(st.lon.values, st.lat.values)]
    # a feed at its stop nearest to the median of its stops (a ferry feed of two ports would
    # otherwise fall in the sea between them)
    placed = st.dropna(subset=["where"]).copy()
    m = (placed["where"] == "metro").values
    keep = ~m
    keep[m] = in_france(placed.lon.values[m], placed.lat.values[m])
    placed = placed[keep]
    med = placed.groupby("feed")[["lon", "lat"]].transform("median")
    placed["d"] = (placed.lon - med.lon) ** 2 + (placed.lat - med.lat) ** 2
    centres = placed.loc[placed.groupby("feed").d.idxmin()].set_index("feed")[["lon", "lat"]]
    centres["where"] = [where(a, b) for a, b in zip(centres.lon, centres.lat)]
    lost = st[st["where"].isna()]
    print("stops outside every frame: %d of %d, feeds %s" % (len(lost), len(st),
                                                             sorted(lost.feed.unique())))

    extent = (-40 * KM, 1270 * KM, 6030 * KM, 7130 * KM)
    w = 6.3
    side = 1.55                     # inches of the left column of insets
    mh = (w - side) * (extent[3] - extent[2]) / (extent[1] - extent[0])
    fig = plt.figure(figsize=(w, mh))
    ax = fig.add_axes([side / w, 0, 1 - side / w, 1])
    draw_base(ax, reg, world, extent, labels=False)
    tr = to_l93()
    tset = set(terr)

    def plot_points(axx, sub, trf):
        x, y = trf.transform(sub.lon.values, sub.lat.values)
        axx.scatter(x, y, s=0.08, c="#3d3a35", linewidths=0, alpha=0.3, zorder=5, rasterized=True)

    def plot_k(axx, cen, trf, size):
        for kmax, c, _ in reversed(K_TIERS):
            sel = cen[[rank.get(f, 999) < kmax and (kmax == 10 or rank.get(f, 999) >= prev(kmax))
                       for f in cen.index]]
            if len(sel):
                x, y = trf.transform(sel.lon.values, sel.lat.values)
                axx.scatter(x, y, s=size, c=c, edgecolors=INK, linewidths=0.35, zorder=8)

    def prev(kmax):
        return {10: 0, 50: 10, 100: 50}[kmax]

    m = st[(st["where"] == "metro") & st.feed.isin(tset)]
    plot_points(ax, m, tr)
    plot_k(ax, centres[(centres["where"] == "metro") & centres.index.isin(rank)], tr, 9)

    # legend
    lx, ly = -25 * KM, 6215 * KM
    ax.text(lx, ly + 20 * KM, "The territory (%s) and the k series" % territory_scale(sc)[0], fontsize=6.5, fontweight="bold",
            va="bottom", zorder=20, path_effects=HALO)
    ax.scatter([lx + 10 * KM], [ly - 5 * KM], s=1.5, c="#3d3a35", alpha=0.6, linewidths=0, zorder=20)
    ax.text(lx + 30 * KM, ly - 5 * KM, "a stop of the %d feeds of the territory" % len(terr),
            fontsize=5.8, va="center", zorder=20, path_effects=HALO)
    for i, (kmax, c, text) in enumerate(K_TIERS):
        yy = ly - (i + 1) * 26 * KM - 5 * KM
        ax.scatter([lx + 10 * KM], [yy], s=9, c=c, edgecolors=INK, linewidths=0.35, zorder=20)
        ax.text(lx + 30 * KM, yy, text, fontsize=5.8, va="center", zorder=20, path_effects=HALO)
    ax.text(lx + 30 * KM, ly - 4 * 26 * KM - 5 * KM, "(a feed, at its most central stop)",
            fontsize=5.5, style="italic", va="center", zorder=20, path_effects=HALO)
    scalebar(ax, 1000 * KM, 6110 * KM, 200)

    # overseas insets, in the left column
    fr = world[world.ADM0_A3.isin(["FRA", "NCL"])]
    others = world[~world.ADM0_A3.isin(["FRA", "NCL"])]
    n = len(OVERSEAS)
    pad = 0.012
    hcell = (1 - pad) / n
    for i, (name, (a, b, c, d), crs) in enumerate(OVERSEAS):
        trl = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
        x0, y0 = trl.transform(a, b)
        x1, y1 = trl.transform(c, d)
        bw = (side - 0.08) / w
        bh = hcell - pad
        axi = fig.add_axes([0.006, 1 - (i + 1) * hcell, bw, bh])
        axi.set_facecolor(SEA)
        axi.add_patch(Rectangle((x0, y0), x1 - x0, y1 - y0, facecolor=SEA, edgecolor="none", zorder=0))
        clipbox = box(a - 1, b - 1, c + 1, d + 1)
        others.clip(clipbox).to_crs(crs).plot(ax=axi, color=NEIGHBOUR, linewidth=0, zorder=1)
        fr.clip(clipbox).to_crs(crs).plot(ax=axi, color=LAND, edgecolor=SEA_EDGE, linewidth=0.3, zorder=2)
        sub = st[(st["where"] == name) & st.feed.isin(tset)]
        plot_points(axi, sub, trl)
        cen = centres[(centres["where"] == name) & centres.index.isin(rank)]
        plot_k(axi, cen, trl, 7)
        # keep the aspect, centre the box
        cxm, cym = (x0 + x1) / 2, (y0 + y1) / 2
        span = max((x1 - x0) / bw / w, (y1 - y0) / bh / mh)
        axi.set_xlim(cxm - span * bw * w / 2, cxm + span * bw * w / 2)
        axi.set_ylim(cym - span * bh * mh / 2, cym + span * bh * mh / 2)
        axi.set_aspect("equal")
        axi.set_xticks([])
        axi.set_yticks([])
        for sp in axi.spines.values():
            sp.set_color("#b9b4aa")
            sp.set_linewidth(0.5)
        nfeeds = sub.feed.nunique()
        axi.text(0.03, 0.96, name, transform=axi.transAxes, fontsize=6, fontweight="bold", va="top",
                 zorder=20, path_effects=HALO)
        axi.text(0.03, 0.80, "%d feed%s" % (nfeeds, "" if nfeeds == 1 else "s"),
                 transform=axi.transAxes, fontsize=5.5, va="top", zorder=20, path_effects=HALO)
        # a 10 km (or 50 km) scale bar
        L = 10 * KM if (x1 - x0) < 150 * KM else 50 * KM
        xl0, xl1 = axi.get_xlim()
        yl0, yl1 = axi.get_ylim()
        bx, by = xl1 - (xl1 - xl0) * 0.06 - L, yl0 + (yl1 - yl0) * 0.08
        axi.plot([bx, bx + L], [by, by], color=INK, lw=0.7, zorder=20)
        axi.text(bx + L / 2, by + (yl1 - yl0) * 0.03, "%d km" % (L / KM), fontsize=5, ha="center",
                 va="bottom", zorder=20, path_effects=HALO)
    ax.text(1262 * KM, 6036 * KM, SOURCES.replace("Tracks: Train Nomade (from OpenStreetMap), SNCF Réseau (ODbL). ", ""),
            fontsize=4.8, color="#6b6b6b", ha="right", va="bottom", zorder=20, linespacing=1.0,
            path_effects=HALO)
    out = os.path.join(OUT, "scales-territory.png")
    fig.savefig(out, dpi=dpi)
    plt.close(fig)
    print("wrote", out)


# ---------------------------------------------------------------- one figure for LNCS

# The figure printed at 12.2 cm x 7.9 cm (LNCS \linewidth), every scale on one map:
# the cities magnified, the rail core (3) and the regional aggregate (7) in place, the
# territory (9) as the stops behind, k as points.
# Per city: centre of the circle on the map (Lambert-93, km), side of its label.
LNCS_AT = {
    "r83281": ((-160, 6985), "right"),    # Rennes
    "r82352": ((-160, 6510), "right"),    # Niort
    "r81678": ((420, 6118), "right"),     # Toulouse
    "r80921": ((1365, 6790), "left", 85),       # Paris
    "tcl": ((1375, 6585), "left", 70),          # Lyon
    "r81023": ((1375, 6395), "left", 70),       # Saint-Étienne
    "r83962": ((1375, 6150), "left-down", 70),  # Bastia
}


def territory_stops(sc):
    terr = territory_scale(sc)[1]["feeds"].split()
    k100 = sc[("k", "100")]["feeds"].split()
    cache = os.path.join(CACHE, "stops-territory-k.pkl")
    if os.path.exists(cache):
        st = pd.read_pickle(cache)
    else:
        st = feed_stops(sorted(set(terr) | set(k100)))
        os.makedirs(CACHE, exist_ok=True)
        st.to_pickle(cache)
    return st, terr, k100


def fig_scales(dpi):
    dep, reg, world = boundaries()
    sc = scales()
    tr = to_l93()
    W, H = 12.2 / 2.54, 7.9 / 2.54
    x0, x1 = -245 * KM, 1465 * KM
    y0 = 6025 * KM
    y1 = y0 + (x1 - x0) * H / W
    extent = (x0, x1, y0, y1)
    fig = plt.figure(figsize=(W, H))
    ax = fig.add_axes([0, 0, 1, 1])
    draw_base(ax, reg, world, extent, labels=False)
    for name, (x, y) in {"UNITED KINGDOM": (330, 7110), "GERMANY": (1180, 7120),
                         "SPAIN": (270, 6095), "ITALY": (1185, 6465)}.items():
        ax.text(x * KM, y * KM, spaced(name), ha="center", va="center", fontsize=5.5,
                color=NEIGHBOUR_TEXT, zorder=3)
    halo = [pe.withStroke(linewidth=1.8, foreground="white")]

    # the stops of the territory, behind everything
    st, terr, k100 = territory_stops(sc)
    m = st[in_metro(st.lon, st.lat) & st.feed.isin(set(terr))]
    x, y = tr.transform(m.lon.values, m.lat.values)
    ax.scatter(x, y, s=0.02, c="#8d8270", linewidths=0, alpha=0.35, zorder=2.5, rasterized=True)

    # the regional aggregate (7), in place
    ara = reg[reg.code == "84"]
    ara.plot(ax=ax, color=ARA_FILL, edgecolor=REGION_EDGE, linewidth=0.4, zorder=2.2)
    ara_lines = [(h, np.asarray(shapely.simplify(shapely.LineString(xy), 300.0).coords))
                 for h, xy in network(region_scale(sc)[1]["feeds"])]
    draw_lines(ax, ara_lines, heavy_lw=0.18, bus_lw=0.12, heavy_c=ARA_LINE, bus_c=ARA_LINE,
               zorder=3, alpha=0.7)
    ax.text(598 * KM, 6432 * KM, "%s  AUVERGNE-RHÔNE-ALPES" % region_scale(sc)[0], fontsize=7, fontweight="bold",
            color=REGION_LABEL, ha="left", va="center", zorder=12, bbox=REGION_BOX)

    # 3: the rail core, on the tracks
    draw_rail(ax, sc[("rail", "3")]["feeds"].split(), scale=0.7)

    # k: the 100 smallest feeds, each at its stop nearest to the median of its stops (a ferry
    # feed of two ports would otherwise fall in the sea between them)
    ks = st[st.feed.isin(set(k100)) & in_metro(st.lon, st.lat)].copy()
    ks = ks[in_france(ks.lon.values, ks.lat.values)]
    med = ks.groupby("feed")[["lon", "lat"]].transform("median")
    ks["d"] = (ks.lon - med.lon) ** 2 + (ks.lat - med.lat) ** 2
    cen = ks.loc[ks.groupby("feed").d.idxmin()].set_index("feed")
    x, y = tr.transform(cen.lon.values, cen.lat.values)
    ax.scatter(x, y, s=5, c=K_TIERS[2][1], edgecolors=INK, linewidths=0.3, zorder=7)

    # 1-8: the cities, magnified
    r = 80 * KM
    for feed, ((ax_, ay_), side, *size_) in LNCS_AT.items():
        spec = CITIES[feed]
        k, row = city_scales(sc)[feed]
        lon, lat = spec["centre"]
        x, y = tr.transform(lon, lat)
        R = spec["radius"] * KM
        rr = size_[0] * KM if size_ else r
        px, py = ax_ * KM, ay_ * KM
        s = rr / R

        def T(xy, x=x, y=y, s=s, px=px, py=py):
            return (xy - (x, y)) * s + (px, py)

        d = np.hypot(px - x, py - y)
        ex, ey = px - (px - x) * rr / d, py - (py - y) * rr / d
        ax.plot([x, ex], [y, ey], color=LOUPE_EDGE, lw=0.4, zorder=8)
        ax.add_patch(Circle((x, y), max(R, 9 * KM), facecolor="none", edgecolor=LOUPE_EDGE, lw=0.4,
                            zorder=8))
        disk = Circle((px, py), rr, facecolor=SEA, edgecolor="none", zorder=9)
        ax.add_patch(disk)
        near = dep[dep.intersects(box(x - R * 1.2, y - R * 1.2, x + R * 1.2, y + R * 1.2))]
        for geom in near.geometry:
            g = shapely.affinity.affine_transform(geom, [s, 0, 0, s, px - s * x, py - s * y])
            gpd.GeoSeries([g]).plot(ax=ax, color=LOUPE_LAND, edgecolor="#e2d6bd", linewidth=0.2,
                                    zorder=9.1)
            ax.collections[-1].set_clip_path(disk)
        dense = feed in ("tcl", "r80921")
        draw_lines(ax, city_lines(row["feeds"])[0], transform=T, heavy_lw=0.35 if dense else 0.45,
                   bus_lw=0.06 if dense else 0.15, zorder=10, clip=disk)
        ax.add_patch(Circle((px, py), rr, facecolor="none", edgecolor=LOUPE_EDGE, lw=0.8, zorder=11))

        city, net = short_label(row)
        sub = "%s · Ø %d km" % (net, 2 * spec["radius"])
        st_, sh_ = table_rows(row["feeds"], "STOP_TIMES"), table_rows(row["feeds"], "SHAPES")
        size = "%s / %s" % (sig2(st_), sig2(sh_) if sh_ else "–")
        # the label beside the circle, on the side of the circle away from the leader
        gap, line = 6 * KM, 33 * KM
        up = y < py and side != "left-down"   # the leader leaves the circle downwards
        ty = py + 0.2 * rr + 2 * line if up else py - 0.2 * rr
        # clear of the circle at the height of the label (0.92 rr left the label of Paris,
        # the largest circle, on its edge)
        if side == "right":
            tx, ha = px + rr + gap, "left"
        elif side in ("left", "left-down"):
            tx, ha = px - rr - gap, "right"
        else:                             # below the circle, right-aligned on it
            tx, ty, ha = px + rr, py - rr - gap - line / 2, "right"
        ax.text(tx, ty, "%s  %s" % (k, city.upper()), fontsize=8, fontweight="bold",
                color=LOUPE_EDGE, ha=ha, va="center", zorder=12, path_effects=halo)
        ax.text(tx, ty - line, sub, fontsize=7, color=INK, ha=ha, va="center",
                zorder=12, path_effects=halo)
        ax.text(tx, ty - 2 * line, size, fontsize=7, color=INK, ha=ha, va="center",
                zorder=12, path_effects=halo)

    # legend, bottom left
    lx, ly, step = -232 * KM, 6360 * KM, 34 * KM
    items = [("line", NET_HEAVY, 0.9, "tram, metro, rail"),
             ("line", NET_BUS, 0.5, "bus, coach"),
             ("line", RAIL_TRACK, 0.7, "3  rail core (width: trips)"),
             ("line", ARA_LINE, 0.7, "%s  Auvergne-Rhône-Alpes" % region_scale(sc)[0]),
             ("dot", "#8d8270", 0, "%s  a stop of the territory" % territory_scale(sc)[0]),
             ("k", K_TIERS[2][1], 0, "k  a feed of k=100"),
             ("text", None, 0, "N / N  stop times / shape points")]
    for i, (kind, c, lw, text) in enumerate(items):
        yy = ly - i * step
        if kind == "line":
            ax.plot([lx, lx + 36 * KM], [yy, yy], color=c, lw=lw, zorder=20)
        elif kind == "dot":
            ax.scatter([lx + 18 * KM], [yy], s=1.5, c=c, linewidths=0, zorder=20)
        elif kind == "k":
            ax.scatter([lx + 18 * KM], [yy], s=5, c=c, edgecolors=INK, linewidths=0.3, zorder=20)
        else:
            ax.text(lx, yy, text, fontsize=7, va="center", zorder=20, path_effects=halo)
            continue
        ax.text(lx + 46 * KM, yy, text, fontsize=7, va="center", zorder=20, path_effects=halo)
    scalebar(ax, lx, 6045 * KM, 100, lw=0.6)
    ax.texts[-1].set_fontsize(6.5)
    ax.text(-115 * KM, y0 + 6 * KM,
            "transport.data.gouv.fr, 2026-11-28;\n"
            "IDFM, TCL: Licence Mobilités. Train Nomade, OSM,\n"
            "SNCF Réseau, SYTRAL, IGN, Natural Earth.",
            fontsize=4.5, color="#6b6b6b", ha="left", va="bottom", zorder=20, path_effects=halo)
    out = os.path.join(OUT, "scales.png")
    fig.savefig(out, dpi=dpi)
    plt.close(fig)
    print("wrote", out)



# ---------------------------------------------------------------- the interactive map of the site

WEB_BUDGET = 4_000_000     # bytes, all the layers together
WEB_LAYER = 350_000        # bytes, the network of one city


def _to_wgs84():
    return Transformer.from_crs(L93, "EPSG:4326", always_xy=True)


def _merged(edges, cell, simplify):
    """{edge of grid cells: value} -> {value: MultiLineString in WGS 84}, the edges of one value
    merged into polylines and simplified (Douglas-Peucker, `simplify` m)."""
    tr = _to_wgs84()
    out = {}
    for v in sorted(set(edges.values())):
        segs = [((a[0] + 0.5) * cell, (a[1] + 0.5) * cell, (b[0] + 0.5) * cell, (b[1] + 0.5) * cell)
                for (a, b), w in edges.items() if w == v]
        g = shapely.line_merge(shapely.MultiLineString([[(p, q), (r, t)] for p, q, r, t in segs]))
        g = shapely.simplify(g, simplify)
        g = shapely.transform(g, lambda xy: np.column_stack(tr.transform(xy[:, 0], xy[:, 1])))
        out[v] = g
    return out


def _grid_edges(lines, cell):
    """Lines snapped to a grid of `cell` m, every stretch once (heavy wins over bus)."""
    edges = {}
    for heavy, xy in lines:
        g = np.floor(np.asarray(xy, dtype=float) / cell).astype(np.int64)
        keep = np.ones(len(g), bool)
        keep[1:] = np.any(g[1:] != g[:-1], axis=1)
        g = g[keep]
        for a, b in zip(map(tuple, g[:-1]), map(tuple, g[1:])):
            k = (a, b) if a <= b else (b, a)
            edges[k] = edges.get(k, False) or bool(heavy)
    return edges


def _geojson(features, digits):
    def rnd(c):
        return [[round(x, digits), round(y, digits)] for x, y in c]
    out = []
    for props, g in features:
        geoms = getattr(g, "geoms", [g])
        coords = [rnd(list(x.coords)) for x in geoms if not x.is_empty and len(x.coords) > 1]
        if coords:
            out.append({"type": "Feature", "properties": props,
                        "geometry": {"type": "MultiLineString", "coordinates": coords}})
    return {"type": "FeatureCollection", "features": out}


WEB_STOPS_BUDGET = 8_000_000   # bytes, all the stop files (fetched only when the map is zoomed in)

MODES = [((0, 0), "tram"), ((1, 1), "metro"), ((2, 2), "rail"), ((3, 3), "bus"), ((4, 4), "ferry"),
         ((5, 5), "cable tram"), ((6, 6), "aerial lift"), ((7, 7), "funicular"), ((11, 11), "trolleybus"),
         ((12, 12), "monorail"), ((100, 199), "rail"), ((200, 299), "coach"), ((400, 499), "metro"),
         ((700, 799), "bus"), ((800, 899), "trolleybus"), ((900, 999), "tram"), ((1000, 1299), "ferry"),
         ((1300, 1399), "aerial lift"), ((1400, 1499), "funicular")]


def mode(route_type):
    """The mode of a GTFS route type, in a word (basic and extended types)."""
    try:
        t = int(route_type)
    except (TypeError, ValueError):
        return "other"
    return next((m for (lo, hi), m in MODES if lo <= t <= hi), "other")


def _calls(feed):
    """The distinct (stop_id, route_id) pairs of the trips of a feed (DuckDB on the normalised
    tables, pandas on an archive)."""
    st = os.path.join(FEEDS, feed, "STOP_TIMES.csv")
    tp = os.path.join(FEEDS, feed, "TRIPS.csv")
    if os.path.exists(st) and os.path.exists(tp) and os.path.getsize(st) and os.path.getsize(tp):
        import duckdb
        con = duckdb.connect()
        con.execute("SET memory_limit='8GB'")
        con.execute("SET threads TO 4")
        q = ("SELECT DISTINCT s.stop_id, t.route_id FROM read_csv(?, all_varchar=true, header=true) s "
             "JOIN read_csv(?, all_varchar=true, header=true) t USING (trip_id)")
        return con.execute(q, [st, tp]).df()
    times = read_table(feed, "STOP_TIMES", ["trip_id", "stop_id"])
    trips = read_table(feed, "TRIPS", ["trip_id", "route_id"])
    return times.merge(trips, on="trip_id")[["stop_id", "route_id"]].drop_duplicates()


def stop_routes(feed):
    """The served stops of a feed for the interactive map: one point per station (a stop with a
    parent station is folded into it), its name and the routes whose trips call there.
    Returns (stops, routes): stops a DataFrame (key, name, lon, lat, routes: a tuple of route
    ids), routes a DataFrame (route_id, label, mode, color, text). Cached."""
    os.makedirs(CACHE, exist_ok=True)
    cpath = os.path.join(CACHE, "stoproutes-%s.pkl" % feed)
    if os.path.exists(cpath):
        with open(cpath, "rb") as f:
            return pickle.load(f)
    s = read_table(feed, "STOPS", ["stop_id", "stop_name", "stop_lat", "stop_lon", "location_type", "parent_station"])
    for c in ("stop_name", "location_type", "parent_station"):
        if c not in s:
            s[c] = None
    s["lat"] = pd.to_numeric(s.stop_lat, errors="coerce")
    s["lon"] = pd.to_numeric(s.stop_lon, errors="coerce")
    ids = set(s.stop_id)
    par = s.parent_station.fillna("")
    s["key"] = np.where(par.isin(ids) & (par != ""), par, s.stop_id)
    calls = _calls(feed)
    calls["key"] = calls.stop_id.map(dict(zip(s.stop_id, s.key)))
    calls = calls.dropna(subset=["key"])
    served = calls.groupby("key").route_id.agg(lambda r: tuple(sorted(set(r))))
    st = s.set_index("stop_id")
    child = s[s.key != s.stop_id].groupby("key")[["lon", "lat"]].mean()
    rows = []
    for key, routes in served.items():
        lon, lat = st.lon.get(key), st.lat.get(key)
        if (pd.isna(lon) or pd.isna(lat) or (lon == 0 and lat == 0)) and key in child.index:
            lon, lat = child.lon[key], child.lat[key]
        if pd.isna(lon) or pd.isna(lat) or (lon == 0 and lat == 0):
            continue
        name = st.stop_name.get(key)
        rows.append((key, "" if pd.isna(name) else str(name), float(lon), float(lat), routes))
    stops = pd.DataFrame(rows, columns=["key", "name", "lon", "lat", "routes"])
    r = read_table(feed, "ROUTES", ["route_id", "route_short_name", "route_long_name", "route_type",
                                    "route_color", "route_text_color"])
    for c in ("route_short_name", "route_long_name", "route_type", "route_color", "route_text_color"):
        if c not in r:
            r[c] = None
    short, long_ = r.route_short_name.fillna("").str.strip(), r.route_long_name.fillna("").str.strip()
    r["label"] = np.where(short != "", short, long_.str.slice(0, 40))
    r["mode"] = r.route_type.map(mode)
    hexa = r"^[0-9A-Fa-f]{6}$"
    r["color"] = np.where(r.route_color.fillna("").str.match(hexa), r.route_color.fillna("").str.upper(), "")
    r["text"] = np.where(r.route_text_color.fillna("").str.match(hexa), r.route_text_color.fillna("").str.upper(), "")
    routes = r[["route_id", "label", "mode", "color", "text"]].reset_index(drop=True)
    with open(cpath, "wb") as f:
        pickle.dump((stops, routes), f)
    return stops, routes


MODE_ORDER = ["metro", "rail", "tram", "monorail", "funicular", "aerial lift", "cable tram", "trolleybus",
              "bus", "coach", "ferry", "other"]


def web_stops(feeds, titles=None):
    """The stop file of a layer of the interactive map: {"feeds": [[feed, title]], "routes":
    [[label, mode, color, text color]], "stops": [[lon, lat, name, [route...], feed]]}, the
    routes of a stop ordered by mode, then by label."""
    titles = titles or {}
    out = {"feeds": [], "routes": [], "stops": []}
    for fi, feed in enumerate(feeds):
        out["feeds"].append([feed, titles.get(feed, feed)])
        stops, routes = stop_routes(feed)
        base = len(out["routes"])
        idx = {}
        rank = {}
        for i, r in enumerate(routes.itertuples(index=False)):
            idx[r.route_id] = base + i
            rank[r.route_id] = (MODE_ORDER.index(r.mode) if r.mode in MODE_ORDER else len(MODE_ORDER),
                                _natural(r.label))
            out["routes"].append([r.label, r.mode, r.color, r.text])
        for t in stops.itertuples(index=False):
            rs = sorted((x for x in t.routes if x in idx), key=lambda x: rank[x])
            out["stops"].append([round(t.lon, 5), round(t.lat, 5), t.name, [idx[x] for x in rs], fi])
    return out


def _natural(label):
    """A sort key that puts 2 before 10."""
    import re
    return [(0, int(p), "") if p.isdigit() else (1, 0, p.lower()) for p in re.split(r"(\d+)", label or "") if p]


K_LAYER = 150_000           # bytes, the feeds of one tier of the k series


def k_lines(feeds, titles, rank):
    """The networks of feeds of the k series, one feature per feed and kind of line, on the
    finest grid that fits K_LAYER (as the cities, every shared stretch kept once)."""
    nets = {f: city_lines(f)[0] for f in feeds}
    for cell in (40.0, 80.0, 160.0, 320.0, 640.0, 1280.0, 2560.0):
        feats = []
        for feed in feeds:
            if not nets[feed]:
                continue
            for heavy, g in _merged(_grid_edges(nets[feed], cell), cell, cell * 0.8).items():
                feats.append(({"feed": feed, "title": titles.get(feed, feed), "rank": rank[feed] + 1,
                               "heavy": heavy}, g))
        fc = _geojson(feats, 5 if cell < 80 else 4 if cell < 320 else 3)
        if len(json.dumps(fc, separators=(",", ":"))) <= K_LAYER:
            break
    return fc, cell


def feed_titles():
    """{feed: title} from snapshot/manifest.csv."""
    p = os.path.join(WL, "manifest.csv")
    if not os.path.exists(p):
        return {}
    with open(p, newline="", encoding="utf-8") as f:
        return {r["feed"]: r["title"] for r in csv.DictReader(f)}


def web_layers(out=None):
    """The layers of the interactive map of the site (maps/web/, GeoJSON in WGS 84, a few MB):
    the network of every city of the cities series (levels 1 to 8, the regional aggregate
    included), the rail core on the tracks and its coaches on the roads, by class of trips.
    The lines are snapped to a grid, every shared stretch kept once, merged and simplified."""
    out = out or os.path.join(BENCH, "maps", "web")
    os.makedirs(out, exist_ok=True)
    sc = scales()
    written, stops = {}, {}
    titles_ = feed_titles()
    for (series, level), row in sorted(sc.items(), key=lambda kv: (kv[0][0], int(kv[0][1]))):
        if series != "cities" or row["feeds"].count(" ") or level == territory_scale(sc)[0]:
            continue
        lines, _ = city_lines(row["feeds"])
        for cell in (40.0, 80.0, 160.0, 320.0, 640.0, 1280.0):     # the finest grid within the budget of a layer
            merged = _merged(_grid_edges(lines, cell), cell, cell * 0.8)
            fc = _geojson([({"level": int(level), "heavy": h}, g) for h, g in merged.items()],
                          5 if cell < 80 else 4 if cell < 320 else 3)
            if len(json.dumps(fc, separators=(",", ":"))) <= WEB_LAYER:
                break
        print("cities %s: grid of %d m" % (level, cell))
        written["cities-%s.geojson" % level] = fc
        stops["stops-cities-%s.json" % level] = web_stops(row["feeds"].split(), titles_)
    rail = sc[("rail", "3")]["feeds"].split()
    for name, (acc, _, _) in (("rail", rail_on_tracks(rail)), ("coach", coaches_on_roads(rail))):
        cls = {}
        for e, c in acc.items():
            cls[e] = max(i for i, (lo, _) in enumerate(RAIL_CLASSES) if c >= lo)
        merged = _merged(cls, GRID, GRID * 1.5)
        written["%s.geojson" % name] = _geojson([({"class": int(k), "trips_from": RAIL_CLASSES[k][0]}, g)
                                                 for k, g in merged.items()], 3)
    stops["stops-rail.json"] = web_stops(rail, titles_)
    k100 = sc[("k", "100")]["feeds"].split()
    rank = {f: i for i, f in enumerate(k100)}
    lo = 0
    for hi, _, _ in K_TIERS:
        tier = k100[lo:hi]
        fc, tol = k_lines(tier, titles_, rank)
        print("k %d: grid of %d m" % (hi, tol))
        written["k-%d.geojson" % hi] = fc
        stops["stops-k-%d.json" % hi] = web_stops(tier, titles_)
        lo = hi
    total = 0
    for name, fc in written.items():
        p = os.path.join(out, name)
        with open(p, "w", encoding="utf-8") as f:
            json.dump(fc, f, separators=(",", ":"))
        total += os.path.getsize(p)
        print("wrote %s (%d kB)" % (p, os.path.getsize(p) // 1000))
    print("web layers: %d kB in all (budget %d kB)" % (total // 1000, WEB_BUDGET // 1000))
    if total > WEB_BUDGET:
        raise SystemExit("the web layers are over their budget")
    total = 0
    for name, d in stops.items():
        p = os.path.join(out, name)
        with open(p, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, separators=(",", ":"))
        total += os.path.getsize(p)
        print("wrote %s (%d stops, %d kB)" % (p, len(d["stops"]), os.path.getsize(p) // 1000))
    print("stop files: %d kB in all (budget %d kB)" % (total // 1000, WEB_STOPS_BUDGET // 1000))
    if total > WEB_STOPS_BUDGET:
        raise SystemExit("the stop files are over their budget")


# ---------------------------------------------------------------- the narrow LNCS figure

# The map of every scale, narrow (Maxime, 2026-12-11), so that a figure fits on its right:
# the frame is France itself, and the circles are in the seas and neighbours around it.
# Per city: centre of the circle (Lambert-93, km), radius (km), side of the label
# (above, below: aligned on the circle's left edge, centre or right edge; left of the circle).
NARROW_W_CM = 7.0                            # 167 km per cm, as at 7.4 cm on 1235 km
NARROW_EXTENT = (95, 1265, 5975, 7120)      # x0, x1, y0, y1, km; x0: the labels of Rennes and Niort
NARROW_AT = {
    "r83281": ((173, 6965), 68, "above", "left"),       # Rennes, in the Channel north of Brittany
    "r82352": ((173, 6600), 68, "below", "left"),       # Niort, by the coast, at the height of Lyon
    "r81678": ((705, 6131), 64, "below", "center"),     # Toulouse: its label on the line of Bastia's (6131 - 64 = 6125 - 58)
    "r83962": ((990, 6125), 58, "below", "center"),     # Bastia, off Toulon
    "r81023": ((1200, 6295), 60, "above", "right"),     # Saint-Étienne, off Nice, on the east edge
    "tcl": ((1196, 6600), 64, "above", "right"),        # Lyon, on the east edge
    "r80921": ((1180, 6960), 80, "above", "right"),     # Paris, north-east, its label at the edges
}


def fig_scales_narrow(dpi):
    dep, reg, world = boundaries()
    sc = scales()
    tr = to_l93()
    x0, x1, y0, y1 = (v * KM for v in NARROW_EXTENT)
    W = NARROW_W_CM / 2.54
    H = W * (y1 - y0) / (x1 - x0)
    fig = plt.figure(figsize=(W, H))
    ax = fig.add_axes([0, 0, 1, 1])
    draw_base(ax, reg, world, (x0, x1, y0, y1), labels=False)
    for name, (x, y) in {"UNITED KINGDOM": (560, 7100), "SPAIN": (470, 6010),
                         "ITALY": (1215, 6470)}.items():
        ax.text(x * KM, y * KM, spaced(name), ha="center", va="center", fontsize=5,
                color=NEIGHBOUR_TEXT, zorder=3)
    halo = [pe.withStroke(linewidth=1.6, foreground="white")]

    st, terr, k100 = territory_stops(sc)
    m = st[in_metro(st.lon, st.lat) & st.feed.isin(set(terr))]
    x, y = tr.transform(m.lon.values, m.lat.values)
    ax.scatter(x, y, s=0.015, c="#8d8270", linewidths=0, alpha=0.35, zorder=2.5, rasterized=True)

    ara = reg[reg.code == "84"]
    ara.plot(ax=ax, color=ARA_FILL, edgecolor=REGION_EDGE, linewidth=0.4, zorder=2.2)
    ara_lines = [(h, np.asarray(shapely.simplify(shapely.LineString(xy), 300.0).coords))
                 for h, xy in network(region_scale(sc)[1]["feeds"])]
    draw_lines(ax, ara_lines, heavy_lw=0.15, bus_lw=0.1, heavy_c=ARA_LINE, bus_c=ARA_LINE,
               zorder=3, alpha=0.7)
    ax.text(640 * KM, 6400 * KM, "%s  AURA" % region_scale(sc)[0], fontsize=6.5, fontweight="bold",
            color=REGION_LABEL, ha="left", va="center", zorder=12, bbox=REGION_BOX)

    draw_rail(ax, sc[("rail", "3")]["feeds"].split(), scale=0.6)

    ks = st[st.feed.isin(set(k100)) & in_metro(st.lon, st.lat)].copy()
    ks = ks[in_france(ks.lon.values, ks.lat.values)]
    med = ks.groupby("feed")[["lon", "lat"]].transform("median")
    ks["d"] = (ks.lon - med.lon) ** 2 + (ks.lat - med.lat) ** 2
    cen = ks.loc[ks.groupby("feed").d.idxmin()].set_index("feed")
    x, y = tr.transform(cen.lon.values, cen.lat.values)
    ax.scatter(x, y, s=4, c=K_TIERS[2][1], edgecolors=INK, linewidths=0.3, zorder=7)

    line, gap = 40 * KM, 8 * KM
    for feed, ((ax_, ay_), rk, side, align) in NARROW_AT.items():
        spec = CITIES[feed]
        k, row = city_scales(sc)[feed]
        lon, lat = spec["centre"]
        x, y = tr.transform(lon, lat)
        R = spec["radius"] * KM
        rr = rk * KM
        px, py = ax_ * KM, ay_ * KM
        s = rr / R

        def T(xy, x=x, y=y, s=s, px=px, py=py):
            return (xy - (x, y)) * s + (px, py)

        d = np.hypot(px - x, py - y)
        ex, ey = px - (px - x) * rr / d, py - (py - y) * rr / d
        ax.plot([x, ex], [y, ey], color=LOUPE_EDGE, lw=0.4, zorder=8)
        ax.add_patch(Circle((x, y), max(R, 9 * KM), facecolor="none", edgecolor=LOUPE_EDGE, lw=0.4,
                            zorder=8))
        disk = Circle((px, py), rr, facecolor=SEA, edgecolor="none", zorder=9)
        ax.add_patch(disk)
        near = dep[dep.intersects(box(x - R * 1.2, y - R * 1.2, x + R * 1.2, y + R * 1.2))]
        for geom in near.geometry:
            g = shapely.affinity.affine_transform(geom, [s, 0, 0, s, px - s * x, py - s * y])
            gpd.GeoSeries([g]).plot(ax=ax, color=LOUPE_LAND, edgecolor="#e2d6bd", linewidth=0.2,
                                    zorder=9.1)
            ax.collections[-1].set_clip_path(disk)
        dense = feed in ("tcl", "r80921")
        draw_lines(ax, city_lines(row["feeds"])[0], transform=T, heavy_lw=0.3 if dense else 0.4,
                   bus_lw=0.05 if dense else 0.12, zorder=10, clip=disk)
        ax.add_patch(Circle((px, py), rr, facecolor="none", edgecolor=LOUPE_EDGE, lw=0.7, zorder=11))

        city, net = short_label(row)
        sub = "%s · Ø %d km" % (net, 2 * spec["radius"])
        # first line (name) at (tx, ty), second line (network) below it
        if side == "left":
            tx, ty, ha = px - rr - gap, py + line / 2, "right"
        else:
            ty = py + rr + gap + line * 1.1 if side == "above" else py - rr - gap - line * 0.45
            tx = {"left": px - rr, "center": px, "right": px + rr}[align]
            ha = align
        ax.text(tx, ty, "%s  %s" % (k, city.upper()), fontsize=7, fontweight="bold",
                color=LOUPE_EDGE, ha=ha, va="center", zorder=12, path_effects=halo)
        ax.text(tx, ty - line, sub, fontsize=6, color=INK, ha=ha, va="center",
                zorder=12, path_effects=halo)

    # legend, bottom left, over the Bay of Biscay and Spain
    lx, ly, step = 105 * KM, 6330 * KM, 38 * KM
    items = [("line", NET_HEAVY, 0.9, "tram, metro, rail"),
             ("line", NET_BUS, 0.5, "bus, coach"),
             ("line", RAIL_TRACK, 0.7, "rail core (3 feeds)"),
             ("line", ARA_LINE, 0.7, "%s  AURA" % region_scale(sc)[0]),
             ("dot", "#8d8270", 0, "%s  a stop of France" % territory_scale(sc)[0]),
             ("k", K_TIERS[2][1], 0, "k  a feed of k=100")]
    for i, (kind, c, lw, text) in enumerate(items):
        yy = ly - i * step
        if kind == "line":
            ax.plot([lx, lx + 36 * KM], [yy, yy], color=c, lw=lw, zorder=20)
        elif kind == "dot":
            ax.scatter([lx + 18 * KM], [yy], s=1.5, c=c, linewidths=0, zorder=20)
        else:
            ax.scatter([lx + 18 * KM], [yy], s=4, c=c, edgecolors=INK, linewidths=0.3, zorder=20)
        ax.text(lx + 46 * KM, yy, text, fontsize=6, va="center", zorder=20, path_effects=halo)
    scalebar(ax, lx, 6010 * KM, 100, lw=0.6)
    ax.texts[-1].set_fontsize(5.5)
    out = os.path.join(OUT, "scales-narrow.png")
    fig.savefig(out, dpi=dpi)
    plt.close(fig)
    print("wrote %s (%.1f x %.1f cm)" % (out, W * 2.54, H * 2.54))


def main():
    global OUT
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--only", choices=["cities", "territory", "scales", "scales-narrow", "coaches", "web"])
    p.add_argument("--out", default=OUT, help="directory of the PNG files (default: %(default)s)")
    p.add_argument("--dpi", type=int, default=300)
    a = p.parse_args()
    OUT = a.out
    os.makedirs(OUT, exist_ok=True)
    fetch_sources()
    fetch_operator_traces()
    if a.only == "web":
        return web_layers()
    if a.only in (None, "cities"):
        fig_cities(a.dpi)
    if a.only in (None, "territory"):
        fig_territory(a.dpi)
    if a.only == "scales":
        fig_scales(a.dpi)
    if a.only == "scales-narrow":
        fig_scales_narrow(a.dpi)
    if a.only in (None, "coaches"):
        fetch_route500()
        fig_cities(a.dpi, coaches=True)


if __name__ == "__main__":
    sys.exit(main())
