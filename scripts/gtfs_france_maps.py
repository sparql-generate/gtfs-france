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

Inputs (read only): workloads/gtfs-france/scales.csv, the normalised feeds
data/gtfs-france/feeds/<feed>/ (or the archive data/gtfs-france/zips/<feed>.zip of a feed not
normalised), and boundaries, downloaded on first use into data/gtfs-france/maps/src/:
  departements.geojson, regions.geojson  IGN ADMIN EXPRESS, Licence Ouverte, via
                                         https://github.com/gregoiredavid/france-geojson
  ne_10m_admin_0_countries.zip           Natural Earth, public domain
  rfn-formes.geojson                     SNCF Reseau, shapes of the lines of the national rail
                                         network, ODbL
The lines of every feed are cached in data/gtfs-france/maps/cache/ (delete it to recompute).

Needs geopandas (>= 1.0), matplotlib, pyproj and scipy, which requirements.txt does not list; the font
is Liberation Sans Narrow (matplotlib falls back to its default font without it).

Usage: python3 scripts/gtfs_france_maps.py [--only cities|territory|scales] [--out DIR] [--dpi 300]
"""

import argparse
import csv
import io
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

BENCH = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FEEDS = os.path.join(BENCH, "data/gtfs-france/feeds")
ZIPS = os.path.join(BENCH, "data/gtfs-france/zips")
WL = os.path.join(BENCH, "workloads/gtfs-france")
SRC = os.path.join(BENCH, "data/gtfs-france/maps/src")
CACHE = os.path.join(BENCH, "data/gtfs-france/maps/cache")
OUT = os.path.join(WL, "maps")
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
}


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

RFN_OPEN = ("EXPLOITE", "S9A3")      # lines in service, or in works
DIAG = []                            # the pairs not routed, for inspection


def rail_on_tracks(feeds):
    """The trips of the rail core laid on the tracks of the national rail network.

    Every pair of consecutive stops of a rail trip (route type 2) is routed on the open lines of the Reseau Ferre
    National (SNCF Reseau) by the shortest path between the track nodes nearest to the two
    stops; every track segment counts the trips that pass on it. Returns
    ([(trips, Nx2 array)], routed pairs, pairs, trips of the unrouted pairs, trips). A pair is
    not routed when a stop is more than 1.5 km from a line in service (a station abroad, a line
    of the RATP) or when the path is much longer than the straight line; a pair not routed
    shorter than 30 km in France is drawn straight, the others (abroad) are left out. Cached."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import dijkstra
    from scipy.spatial import cKDTree

    cpath = os.path.join(CACHE, "rail-%s.pkl" % "-".join(feeds))
    if os.path.exists(cpath):
        with open(cpath, "rb") as f:
            return pickle.load(f)
    rfn = gpd.read_file(os.path.join(SRC, "rfn-formes.geojson"))
    rfn = rfn[rfn.mnemo.isin(RFN_OPEN)].to_crs(L93)
    # the graph: every vertex of the simplified lines; the ends of a line joined to the
    # nearest vertex of another line within 1 km (junctions)
    coords, line_of, edges = [], [], []
    n = 0
    for li, geom in enumerate(rfn.geometry):
        xy = np.asarray(shapely.simplify(geom, 20.0).coords)[:, :2]
        coords.append(xy)
        line_of.append(np.full(len(xy), li))
        edges.append(np.column_stack([np.arange(n, n + len(xy) - 1), np.arange(n + 1, n + len(xy))]))
        n += len(xy)
    xy = np.vstack(coords)
    line_of = np.concatenate(line_of)
    edges = np.vstack(edges)
    tree = cKDTree(xy)
    ends = np.concatenate([[0], np.cumsum([len(c) for c in coords])])
    extra = []
    for li in range(len(coords)):
        for v in (ends[li], ends[li + 1] - 1):
            for w in tree.query_ball_point(xy[v], 1000.0):
                if line_of[w] != li:
                    extra.append((v, w))
    # lines that cross or touch away from their ends
    extra += [(i, j) for i, j in tree.query_pairs(25.0) if line_of[i] != line_of[j]]
    if extra:
        edges = np.vstack([edges, np.array(extra)])
    w = np.hypot(*(xy[edges[:, 0]] - xy[edges[:, 1]]).T) + 1e-3
    graph = coo_matrix((np.concatenate([w, w]),
                        (np.concatenate([edges[:, 0], edges[:, 1]]),
                         np.concatenate([edges[:, 1], edges[:, 0]]))), shape=(n, n)).tocsr()

    # the pairs of consecutive stops, with their number of trips
    tr = to_l93()
    pairs = {}
    stop_xy = {}
    total_trips = 0
    for feed in feeds:
        st = read_table(feed, "STOP_TIMES", ["trip_id", "stop_id", "stop_sequence"])
        routes = read_table(feed, "ROUTES", ["route_id", "route_type"])
        trips = read_table(feed, "TRIPS", ["trip_id", "route_id"])
        rail = set(routes.route_id[routes.route_type.astype(str) == "2"])
        st = st[st.trip_id.isin(set(trips.trip_id[trips.route_id.isin(rail)]))]
        st["seq"] = pd.to_numeric(st.stop_sequence, errors="coerce")
        st = st.dropna(subset=["seq"]).sort_values(["trip_id", "seq"], kind="stable")
        nxt = st.shift(-1)
        same = st.trip_id.values == nxt.trip_id.values
        a = (feed + "/" + st.stop_id.values[same].astype(str))
        b = (feed + "/" + nxt.stop_id.values[same].astype(str))
        swap = a > b
        df = pd.DataFrame({"a": np.where(swap, b, a), "b": np.where(swap, a, b)})
        df = df[df.a != df.b]
        for (u, v), c in df.value_counts().items():
            pairs[(u, v)] = pairs.get((u, v), 0) + c
        total_trips += df.shape[0]
        s = stops_lonlat(feed)
        x, y = tr.transform(s.lon.values, s.lat.values)
        stop_xy.update(zip(feed + "/" + s.stop_id.astype(str), zip(x, y)))
    names = sorted({u for p in pairs for u in p} & set(stop_xy))
    sxy = np.array([stop_xy[u] for u in names])
    dist, node = tree.query(sxy)
    snap = {u: int(k) for u, k, d in zip(names, node, dist) if d <= 1500.0}

    # route, origin by origin
    by_origin = {}
    unrouted = 0
    for (u, v), c in pairs.items():
        if u in snap and v in snap and snap[u] != snap[v]:
            by_origin.setdefault(snap[u], []).append(
                (snap[v], c, np.hypot(*np.subtract(stop_xy[u], stop_xy[v])), u, v))
        elif not (u in snap and v in snap and snap[u] == snap[v]):
            unrouted += c
            DIAG.append(("snap", u, v, c))
    count = {}
    origins = sorted(by_origin)
    routed = 0
    for i in range(0, len(origins), 64):
        batch = origins[i:i + 64]
        limit = max(1.6 * d + 15 * KM for o in batch for _, _, d, _, _ in by_origin[o])
        dmat, pred = dijkstra(graph, indices=batch, limit=limit, return_predecessors=True)
        for row, o in enumerate(batch):
            for t, c, d, u, v in by_origin[o]:
                if not np.isfinite(dmat[row, t]) or dmat[row, t] > 1.6 * d + 15 * KM:
                    unrouted += c
                    DIAG.append(("path", u, v, c, d, dmat[row, t]))
                    continue
                routed += 1
                k = t
                while k != o:
                    j = pred[row, k]
                    e = (min(j, k), max(j, k))
                    count[e] = count.get(e, 0) + c
                    k = j
    segs = [(c, xy[[a, b]]) for (a, b), c in count.items()]
    # a short pair not routed, both stops in France (the RER on the lines of the RATP, a gap in
    # the shapes of the lines): a straight segment
    short = 0
    for kind, u, v, c, *rest in DIAG:
        if u in stop_xy and v in stop_xy:
            p, q = np.asarray(stop_xy[u]), np.asarray(stop_xy[v])
            if np.hypot(*(p - q)) < 30 * KM and in_france(*to_l93().transform(*np.array([p, q]).T,
                                                                               direction="INVERSE")).all():
                segs.append((c, np.array([p, q])))
                short += c
    out = (segs, routed, len(pairs), unrouted - short, total_trips)
    os.makedirs(CACHE, exist_ok=True)
    with open(cpath, "wb") as f:
        pickle.dump(out, f)
    return out


RAIL_CLASSES = [(1, 0.2), (50, 0.45), (200, 0.75), (800, 1.1)]   # trips -> line width (pt)
RAIL_TRACK = "#5b5650"


def draw_rail(ax, feeds, scale=1.0, zorder=4):
    segs, routed, npairs, unrouted, trips = rail_on_tracks(feeds)
    print("rail core on the tracks: %d of %d pairs of stops routed; %d of %d stop-to-stop "
          "passages left out" % (routed, npairs, unrouted, trips))
    for i, (lo, lw) in enumerate(RAIL_CLASSES):
        hi = RAIL_CLASSES[i + 1][0] if i + 1 < len(RAIL_CLASSES) else float("inf")
        part = [xy for c, xy in segs if lo <= c < hi]
        if part:
            ax.add_collection(LineCollection(part, colors=RAIL_TRACK, linewidths=lw * scale,
                                             zorder=zorder + i * 0.01, capstyle="round"))


def scales():
    with open(os.path.join(WL, "scales.csv"), newline="", encoding="utf-8") as f:
        return {(r["series"], r["scale"]): r for r in csv.DictReader(f)}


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
           "Tracks: SNCF Réseau (ODbL). Boundaries: IGN ADMIN EXPRESS, Natural Earth. Lambert-93.")

# ---------------------------------------------------------------- figure 1: cities

# Cities of the cities series: centre (lon, lat) of the magnified view, radius of the view
# (km), centre of the circle on the map (Lambert-93, km), side of the label.
CITIES = {
    "1": dict(centre=(9.4475, 42.6970), radius=7, at=(1060, 6110), label="left"),
    "2": dict(centre=(-0.4590, 46.3230), radius=10, at=(210, 6440), label="below"),
    "3": dict(centre=(4.3870, 45.4400), radius=12, at=(1150, 6430), label="below"),
    "4": dict(centre=(1.4440, 43.6040), radius=15, at=(470, 6050), label="right"),
    "5": dict(centre=(-1.6780, 48.1110), radius=14, at=(10, 6860), label="above"),
    "6": dict(centre=(4.8400, 45.7600), radius=12, at=(1150, 6610), label="above"),
    "7": dict(centre=(-1.5540, 47.2180), radius=14, at=(80, 6655), label="left"),
    "8": dict(centre=(2.3480, 48.8560), radius=30, at=(560, 7210), label="left"),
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


def fig_cities(dpi):
    dep, reg, world = boundaries()
    sc = scales()
    tr = to_l93()
    extent = (-150 * KM, 1420 * KM, 5960 * KM, 7360 * KM)
    w = 6.3
    h = w * (extent[3] - extent[2]) / (extent[1] - extent[0])
    fig = plt.figure(figsize=(w, h))
    ax = fig.add_axes([0, 0, 1, 1])
    draw_base(ax, reg, world, extent)

    # 9: the regional aggregate, in place
    ara = reg[reg.code == "84"]
    ara.plot(ax=ax, color=ARA_FILL, edgecolor=REGION_EDGE, linewidth=0.6, zorder=2.2)
    ara_lines = [(h, np.asarray(shapely.simplify(shapely.LineString(xy), 150.0).coords))
                 for h, xy in network(sc[("cities", "9")]["feeds"])]
    draw_lines(ax, ara_lines, heavy_lw=0.25, bus_lw=0.15, heavy_c=ARA_LINE, bus_c=ARA_LINE,
               zorder=3, alpha=0.8)
    cx, cy = ara.geometry.iloc[0].representative_point().coords[0]
    cx, cy = 690 * KM, cy - 10 * KM
    ax.text(cx - 40 * KM, cy - 95 * KM, "9", fontsize=9, fontweight="bold", color=LOUPE_EDGE,
            ha="right", va="center", zorder=12, path_effects=HALO)
    ax.text(cx - 34 * KM, cy - 95 * KM, spaced("AUVERGNE-RHÔNE-ALPES"), fontsize=6, color=REGION_TEXT,
            ha="left", va="center", zorder=12, path_effects=HALO)
    ax.text(cx - 34 * KM, cy - 113 * KM, "regional aggregate (shapes)", fontsize=5.5,
            style="italic", color=REGION_TEXT, ha="left", va="center", zorder=12, path_effects=HALO)

    # 3 (rail series): the rail core, on the tracks
    draw_rail(ax, sc[("rail", "3")]["feeds"].split())

    # 1..8: the cities, magnified
    for k, spec in CITIES.items():
        row = sc[("cities", k)]
        lon, lat = spec["centre"]
        x, y = tr.transform(lon, lat)
        R = spec["radius"] * KM
        r = PARIS_R if k == "8" else LOUPE_R
        px, py = spec["at"][0] * KM, spec["at"][1] * KM
        s = r / R

        def T(xy, x=x, y=y, s=s, px=px, py=py):
            return (xy - (x, y)) * s + (px, py)

        # leader from the true place to the circle
        d = np.hypot(px - x, py - y)
        ex, ey = px - (px - x) * r / d, py - (py - y) * r / d
        ax.plot([x, ex], [y, ey], color=LOUPE_EDGE, lw=0.5, zorder=8)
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
        dense = k in ("6", "8")
        draw_lines(ax, network(row["feeds"]), transform=T, heavy_lw=0.45 if dense else 0.55,
                   bus_lw=0.1 if dense else 0.22, zorder=10, clip=disk)
        ax.add_patch(Circle((px, py), r, facecolor="none", edgecolor=LOUPE_EDGE, lw=1.0, zorder=11))

        city, net = short_label(row)
        sub = "%s · Ø %d km" % (net, 2 * spec["radius"])
        if k == "6":
            sub += " · no shapes"
        pos = spec["label"]
        gap = 14 * KM
        line = 25 * KM            # from the name to the line below it
        if pos == "below":
            tx, ty, ha = px, py - r - gap - 6 * KM, "center"
        elif pos == "above":
            tx, ty, ha = px, py + r + gap + line + 2 * KM, "center"
        elif pos == "left":
            tx, ty, ha = px - r - gap, py + 8 * KM, "right"
        else:
            tx, ty, ha = px + r + gap, py + 8 * KM, "left"
        ax.text(tx, ty, "%s  %s" % (k, city.upper()), fontsize=8, fontweight="bold",
                color=LOUPE_EDGE, ha=ha, va="center", zorder=12, path_effects=HALO)
        ax.text(tx, ty - line, sub, fontsize=5.8, color=INK, ha=ha, va="center",
                zorder=12, path_effects=HALO)

    # legend
    lx, ly = -130 * KM, 6250 * KM
    items = [("line", NET_HEAVY, 1.0, "tram, metro, rail (shapes)"),
             ("line", NET_BUS, 0.6, "bus, coach (shapes)"),
             ("rail", RAIL_TRACK, 0, "rail core (3), on the tracks of SNCF Réseau;\nwidth: 1-49, 50-199, 200-799, 800+ trips"),
             ("line", ARA_LINE, 0.8, "Auvergne-Rhône-Alpes (9)"),
             ("circle", LOUPE_EDGE, 0.8, "area magnified in the circle")]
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
    ax.text(1410 * KM, 5968 * KM, SOURCES,
            fontsize=4.8, color="#6b6b6b", ha="right", va="bottom", zorder=20, linespacing=1.0)
    out = os.path.join(OUT, "scales-cities.png")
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
    terr = sc[("cities", "10")]["feeds"].split()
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
    ax.text(lx, ly + 20 * KM, "The territory (10) and the k series", fontsize=6.5, fontweight="bold",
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
    ax.text(1262 * KM, 6036 * KM, SOURCES.replace("Tracks: SNCF Réseau (ODbL). ", ""),
            fontsize=4.8, color="#6b6b6b", ha="right", va="bottom", zorder=20, linespacing=1.0,
            path_effects=HALO)
    out = os.path.join(OUT, "scales-territory.png")
    fig.savefig(out, dpi=dpi)
    plt.close(fig)
    print("wrote", out)


# ---------------------------------------------------------------- one figure for LNCS

# The figure printed at 12.2 cm x 7.9 cm (LNCS \linewidth), every scale on one map:
# 1-8 magnified, 3 and 9 in place, 10 as the stops behind, k as points.
# Per city: centre of the circle on the map (Lambert-93, km), side of its label.
LNCS_AT = {
    "5": ((-160, 6985), "right"),
    "7": ((-160, 6790), "right"),
    "2": ((-160, 6595), "right"),
    "4": ((420, 6118), "right"),
    "8": ((1360, 7030), "left"),
    "6": ((1370, 6800), "left"),
    "3": ((1370, 6590), "left"),
    "1": ((1370, 6250), "left"),
}


def territory_stops(sc):
    terr = sc[("cities", "10")]["feeds"].split()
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
                         "SPAIN": (190, 6150), "ITALY": (1230, 6400)}.items():
        ax.text(x * KM, y * KM, spaced(name), ha="center", va="center", fontsize=5.5,
                color=NEIGHBOUR_TEXT, zorder=3)
    halo = [pe.withStroke(linewidth=1.8, foreground="white")]

    # 10: the stops of the territory, behind everything
    st, terr, k100 = territory_stops(sc)
    m = st[in_metro(st.lon, st.lat) & st.feed.isin(set(terr))]
    x, y = tr.transform(m.lon.values, m.lat.values)
    ax.scatter(x, y, s=0.02, c="#8d8270", linewidths=0, alpha=0.35, zorder=2.5, rasterized=True)

    # 9: the regional aggregate, in place
    ara = reg[reg.code == "84"]
    ara.plot(ax=ax, color=ARA_FILL, edgecolor=REGION_EDGE, linewidth=0.4, zorder=2.2)
    ara_lines = [(h, np.asarray(shapely.simplify(shapely.LineString(xy), 300.0).coords))
                 for h, xy in network(sc[("cities", "9")]["feeds"])]
    draw_lines(ax, ara_lines, heavy_lw=0.18, bus_lw=0.12, heavy_c=ARA_LINE, bus_c=ARA_LINE,
               zorder=3, alpha=0.7)
    ax.text(700 * KM, 6395 * KM, "9  AUVERGNE-RHÔNE-ALPES", fontsize=7, fontweight="bold",
            color=REGION_TEXT, ha="left", va="center", zorder=12, path_effects=halo)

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
    for k, ((ax_, ay_), side) in LNCS_AT.items():
        spec = CITIES[k]
        row = sc[("cities", k)]
        lon, lat = spec["centre"]
        x, y = tr.transform(lon, lat)
        R = spec["radius"] * KM
        rr = 92 * KM if k == "8" else r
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
        dense = k in ("6", "8")
        draw_lines(ax, network(row["feeds"]), transform=T, heavy_lw=0.35 if dense else 0.45,
                   bus_lw=0.06 if dense else 0.15, zorder=10, clip=disk)
        ax.add_patch(Circle((px, py), rr, facecolor="none", edgecolor=LOUPE_EDGE, lw=0.8, zorder=11))

        city, net = short_label(row)
        sub = "%s · Ø %d km" % (net, 2 * spec["radius"])
        if k == "6":
            sub = "%s · Ø %d km, no shapes" % (net, 2 * spec["radius"])
        # the label beside the circle, on the side of the circle away from the leader
        gap, line = 6 * KM, 30 * KM
        up = y < py                       # the leader leaves the circle downwards
        ty = py + 0.62 * rr if up else py - 0.62 * rr + line
        if side == "right":
            tx, ha = px + rr * 0.92 + gap, "left"
        else:
            tx, ha = px - rr * 0.92 - gap, "right"
        ax.text(tx, ty, "%s  %s" % (k, city.upper()), fontsize=8, fontweight="bold",
                color=LOUPE_EDGE, ha=ha, va="center", zorder=12, path_effects=halo)
        ax.text(tx, ty - line, sub, fontsize=7, color=INK, ha=ha, va="center",
                zorder=12, path_effects=halo)

    # legend, bottom left
    lx, ly, step = -232 * KM, 6430 * KM, 33 * KM
    items = [("line", NET_HEAVY, 0.9, "tram, metro, rail"),
             ("line", NET_BUS, 0.5, "bus, coach"),
             ("line", RAIL_TRACK, 0.7, "3  rail core (width: trips)"),
             ("line", ARA_LINE, 0.7, "9  Auvergne-Rhône-Alpes"),
             ("dot", "#8d8270", 0, "10  a stop of the territory"),
             ("k", K_TIERS[2][1], 0, "k  a feed of k 100")]
    for i, (kind, c, lw, text) in enumerate(items):
        yy = ly - i * step
        if kind == "line":
            ax.plot([lx, lx + 36 * KM], [yy, yy], color=c, lw=lw, zorder=20)
        elif kind == "dot":
            ax.scatter([lx + 18 * KM], [yy], s=1.5, c=c, linewidths=0, zorder=20)
        else:
            ax.scatter([lx + 18 * KM], [yy], s=5, c=c, edgecolors=INK, linewidths=0.3, zorder=20)
        ax.text(lx + 46 * KM, yy, text, fontsize=7, va="center", zorder=20, path_effects=halo)
    scalebar(ax, lx, 6045 * KM, 100, lw=0.6)
    ax.texts[-1].set_fontsize(6.5)
    ax.text(x1 - 6 * KM, y0 + 6 * KM,
            "transport.data.gouv.fr, 2026-11-28; IDFM, TCL: Licence Mobilités. SNCF Réseau, IGN, Natural Earth.",
            fontsize=4.5, color="#6b6b6b", ha="right", va="bottom", zorder=20, path_effects=halo)
    out = os.path.join(OUT, "scales.png")
    fig.savefig(out, dpi=dpi)
    plt.close(fig)
    print("wrote", out)



def main():
    global OUT
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--only", choices=["cities", "territory", "scales"])
    p.add_argument("--out", default=OUT, help="directory of the PNG files (default: %(default)s)")
    p.add_argument("--dpi", type=int, default=300)
    a = p.parse_args()
    OUT = a.out
    os.makedirs(OUT, exist_ok=True)
    fetch_sources()
    if a.only in (None, "cities"):
        fig_cities(a.dpi)
    if a.only in (None, "territory"):
        fig_territory(a.dpi)
    if a.only == "scales":
        fig_scales(a.dpi)


if __name__ == "__main__":
    sys.exit(main())
