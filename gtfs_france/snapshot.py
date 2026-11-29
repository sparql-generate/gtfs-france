#!/usr/bin/env python3
"""GTFS France: a dated snapshot of real GTFS feeds of the French National Access Point
(transport.data.gouv.fr), laid out as GTFS-Madrid-Bench.

The data are not versioned in git. This script rebuilds them from the committed manifest
(snapshot/manifest.csv), which records, for every feed, the permanent URL of the
archived copy kept by transport.data.gouv.fr, the original URL, the date of the copy, the
SHA-256 of the archive, its licence and its producer.

Steps (each one reads the output of the previous one; data under data/):

  unpack-catalog  the catalogue of 2026-11-28 as it was recorded (snapshot/catalog/: the
              catalogue, the records of its datasets, the candidates) into data/catalog/,
              in place of the steps catalog and candidates, whose answers change every day
  catalog     the catalogue of the National Access Point (/api/datasets) and, for every
              dataset with a GTFS resource, its record with the history of its resources
  candidates  one row per GTFS resource: licence, statistics, last archived copy, and the
              reason it is excluded, if it is (catalog/candidates.csv)
  select      the scales of the three series and the feeds they need (manifest.csv,
              one row per feed; scales.csv, the feeds of every scale):
                rail 3      the rail core (SNCF TGV-Intercités-TER, Transilien, Trenitalia)
                cities 1-11 one network per level, by the triples of the official mapping
                            (CITIES): eight cities, a region (one regional aggregate), Paris,
                            then the whole territory
                k 10-100    the K smallest regional or urban feeds with shapes, by the
                            uncompressed size of their archive: the number of feeds grows
                            tenfold, the volume stays below that of one city (37 MB at K = 100)
  fetch       the archives of the manifest, from their permanent URL, SHA-256 checked
              (the first fetch records it in the manifest)
  build       every feed normalised to the layout of GTFS-Madrid-Bench (feeds/<feed>/), and
              every scale (<series>/<scale>/): one set of files per feed, and the same
              tables concatenated with a column feed_id (concat/)
  stats       rows and bytes per table and feed (stats.csv), and per scale

Usage: python3 -m gtfs_france.snapshot <step> [options]; `all` runs unpack-catalog, fetch,
build, stats.
"""
import argparse
import csv
import datetime
import hashlib
import io
import json
import os
import re
import shutil
import sys
import time
import urllib.request
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
# the checkout of GTFS France; GTFS_FRANCE_DATA: the directory of the data (archives,
# normalised feeds, scales), about 25 GB once built, on a larger file system if need be
ROOT = os.path.dirname(HERE)
DATA = os.path.abspath(os.environ.get("GTFS_FRANCE_DATA") or os.path.join(ROOT, "data"))
WL = os.path.join(ROOT, "snapshot")
MANIFEST = os.path.join(WL, "manifest.csv")
SCALES = os.path.join(WL, "scales.csv")
API = "https://transport.data.gouv.fr/api/datasets"
UA = "gtfs-france (research benchmark of knowledge graph construction)"
csv.field_size_limit(1 << 30)

# The rail core: three national rail feeds (dataset ids of transport.data.gouv.fr)
CORE = {
    "6853c089b3ed5781f6adfdf7": "sncf",        # Réseau SNCF TGV, Intercités et TER (ODbL)
    "563dd039b5950814b0588710": "transilien",  # SNCF Transilien (ODbL)
    "64635525318cc75a9a8a771f": "trenitalia",  # Réseau national Trenitalia France (LO 2.0)
}
# Licences under which the snapshot may be redistributed (README, Licences)
LICENCES = {"odc-odbl": "ODbL-1.0", "lov2": "etalab-2.0", "fr-lo": "etalab-1.0"}
# Feeds under the Licence Mobilités taken in by decision (Maxime, 2026-11-28): measured,
# never redistributed (the manifest gives their producer's URL and their SHA-256). Lyon
# (TCL, 65812) waits for a decision on its access conditions (an account on
# data.grandlyon.com): not downloaded.
MOBILITY = {80921: "Île-de-France Mobilités"}
MOBILITY_SPDX = "LicenceRef-Licence-Mobilites-2021"
# Archives that are not on the Access Point's history: downloaded by hand from the producer's
# platform, which needs an account (Licence Mobilités, art. 4.1). The file is copied into
# data/manual/ and checked by its SHA-256; it is never redistributed.
MANUAL = {
    "tcl": {   # Lyon: downloaded by Maxime Lefrançois from his data.grandlyon.com account
        "file": "manual/GTFS_TCL.ZIP",
        "dataset_id": "5de42c4d8b4c417a10e62ec9", "resource_id": "",
        "title": "Réseau urbain TCL", "publisher": "SYTRAL Mobilités",
        "licence": "mobility-licence",
        "page_url": "https://data.grandlyon.com/portail/fr/jeux-de-donnees/horaires-theoriques-reseau-transports-commun-lyonnais/telechargements",
        "original_url": "https://download.data.grandlyon.com/files/rdata/tcl_sytral.tcltheorique/GTFS_TCL.ZIP",
        "archived_at": "2026-11-27 (modified), downloaded on 2026-11-28 from the account of Maxime Lefrançois",
        "filesize": "27031777",
        "sha256": "1daec6cf35049c9dddbb35fd12782c61ff053b214ee3c45a7bcd3bb4f0e21ca7",
        "trips": "171753", "has_shapes": "False", "networks": "TCL SYTRAL",
    },
}
# A feed derived from an archive at build time: name -> (feed of the archive, filter).
# IDFM without its rail routes (RER, Transilien), which the rail core also has.
DERIVED = {"r80921-norail": ("r80921", "norail")}
# route_type of a rail route: GTFS 2, and the extended types 100-117 (railway services)
RAIL_TYPES = {"2"} | {str(t) for t in range(100, 118)}
# the networks of IDFM that its derived form removes (rail routes)
NORAIL_NETWORKS = {"RER", "TER", "Transilien"}

# The tables of GTFS-Madrid-Bench (data/gtfs/<scale>/*.csv), their columns in its order,
# and the GTFS file each one comes from
TABLES = {
    "AGENCY": ("agency.txt", ["agency_id", "agency_name", "agency_url", "agency_timezone",
                              "agency_lang", "agency_phone", "agency_fare_url"]),
    "CALENDAR": ("calendar.txt", ["service_id", "monday", "tuesday", "wednesday", "thursday",
                                  "friday", "saturday", "sunday", "start_date", "end_date"]),
    "CALENDAR_DATES": ("calendar_dates.txt", ["service_id", "date", "exception_type"]),
    "FEED_INFO": ("feed_info.txt", ["feed_publisher_name", "feed_publisher_url", "feed_lang",
                                    "feed_start_date", "feed_end_date", "feed_version"]),
    "FREQUENCIES": ("frequencies.txt", ["trip_id", "start_time", "end_time", "headway_secs",
                                        "exact_times"]),
    "ROUTES": ("routes.txt", ["route_id", "agency_id", "route_short_name", "route_long_name",
                              "route_desc", "route_type", "route_url", "route_color",
                              "route_text_color"]),
    "SHAPES": ("shapes.txt", ["shape_id", "shape_pt_lat", "shape_pt_lon", "shape_pt_sequence",
                              "shape_dist_traveled"]),
    "STOPS": ("stops.txt", ["stop_id", "stop_code", "stop_name", "stop_desc", "stop_lat",
                            "stop_lon", "zone_id", "stop_url", "location_type",
                            "parent_station", "stop_timezone", "wheelchair_boarding"]),
    "STOP_TIMES": ("stop_times.txt", ["trip_id", "arrival_time", "departure_time", "stop_id",
                                      "stop_sequence", "stop_headsign", "pickup_type",
                                      "drop_off_type", "shape_dist_traveled"]),
    "TRIPS": ("trips.txt", ["route_id", "service_id", "trip_id", "trip_headsign",
                            "trip_short_name", "direction_id", "block_id", "shape_id",
                            "wheelchair_accessible"]),
}
DATES = {"start_date", "end_date", "date", "feed_start_date", "feed_end_date"}
MANIFEST_FIELDS = ["feed", "dataset_id", "resource_id", "title", "publisher",
                   "licence", "licence_spdx", "page_url", "original_url", "permanent_url",
                   "archived_at", "filesize", "sha256", "trips", "has_shapes", "networks",
                   "redistribute", "source"]


def get(url, dest=None, tries=4):
    """GET with a polite pause between attempts; the body, or written to dest."""
    for attempt in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=120) as r:
                if dest is None:
                    return r.read()
                with open(dest + ".part", "wb") as f:
                    shutil.copyfileobj(r, f, 1 << 20)
                os.rename(dest + ".part", dest)
                return dest
        except Exception as e:  # noqa: BLE001 (network errors of every kind)
            if attempt == tries - 1:
                raise
            print("  retry %s: %s" % (url, e), file=sys.stderr)
            time.sleep(5 * (attempt + 1))


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


# --------------------------------------------------------------------------- catalogue

def cmd_catalog(a):
    d = os.path.join(DATA, "catalog")
    os.makedirs(os.path.join(d, "datasets"), exist_ok=True)
    listing = os.path.join(d, "datasets-%s.json" % a.date)
    if not os.path.exists(listing):
        get(API, listing)
    datasets = json.load(open(listing, encoding="utf-8"))
    gtfs = [x for x in datasets if any(r.get("format") == "GTFS" for r in x["resources"])]
    print("%d datasets, %d with a GTFS resource" % (len(datasets), len(gtfs)))
    for i, x in enumerate(gtfs):
        out = os.path.join(d, "datasets", x["id"] + ".json")
        if not os.path.exists(out):
            get("%s/%s" % (API, x["id"]), out)
            time.sleep(a.pause)
        if i % 50 == 0:
            print("  %d/%d" % (i, len(gtfs)))


def last_copy(record, resource_id):
    """The most recent archived copy of a resource in the history of its dataset."""
    copies = [h["payload"] for h in record.get("history", [])
              if h.get("resource_id") == resource_id and h.get("payload", {}).get("permanent_url")]
    copies.sort(key=lambda p: p.get("download_datetime", ""))
    return copies[-1] if copies else None


# The value of an access key in a URL of a producer, as the catalogue publishes it, is not
# copied into the files of the snapshot: the archives are fetched from their permanent URL.
SECRET_PARAM = re.compile(r'([?&](?:[Aa]pi_?[Kk]ey|[Kk]ey|secret|sig|token|access_token))=[^&"\s,<>\\]+')


def redact_url(url):
    """The URL with the value of every access-key parameter replaced by REDACTED."""
    return SECRET_PARAM.sub(r"\1=REDACTED", url or "")


def cmd_candidates(a):
    d = os.path.join(DATA, "catalog")
    listing = os.path.join(d, "datasets-%s.json" % a.date)
    rows = []
    for x in json.load(open(listing, encoding="utf-8")):
        res = [r for r in x["resources"] if r.get("format") == "GTFS"]
        if not res:
            continue
        rec_path = os.path.join(d, "datasets", x["id"] + ".json")
        record = json.load(open(rec_path, encoding="utf-8")) if os.path.exists(rec_path) else {}
        for r in res:
            m = r.get("metadata") or {}
            s = m.get("stats") or {}
            p = last_copy(record, r["id"]) or {}
            sizes = {z["file_name"]: z.get("uncompressed_size", 0) for z in p.get("zip_metadata", [])}
            row = {
                "dataset_id": x["id"], "resource_id": r["id"], "title": x["title"],
                "publisher": (x.get("publisher") or {}).get("name", ""),
                "licence": x["licence"], "page_url": x.get("page_url", ""),
                "original_url": redact_url(r.get("original_url", "")),
                "url": redact_url(r.get("url", "")),
                "available": r.get("is_available"), "has_shapes": m.get("has_shapes"),
                "modes": " ".join(m.get("modes") or []), "end_date": m.get("end_date") or "",
                "trips": s.get("trips_count") or 0, "routes": s.get("routes_count") or 0,
                "stops": s.get("stops_count") or 0,
                "permanent_url": p.get("permanent_url", ""),
                "archived_at": p.get("download_datetime", ""),
                "filesize": p.get("filesize") or p.get("total_compressed_size") or 0,
                "uncompressed": p.get("total_uncompressed_size") or 0,
                "stop_times_bytes": sizes.get("stop_times.txt", 0),
                "shapes_bytes": sizes.get("shapes.txt", 0),
                "networks": "|".join(sorted(m.get("networks") or [])),
                "aggregate": x["title"].startswith("Agrégat"),
            }
            row["excluded"] = exclusion(row, x, a.date)
            row["territory_excluded"] = territory_exclusion(row, x, a.date)
            rows.append(row)
    # one resource per dataset: the one with the most trips (then the smallest id)
    best = {}
    for r in rows:
        if r["excluded"]:
            continue
        k = r["dataset_id"]
        if k not in best or (r["trips"], -r["resource_id"]) > (best[k]["trips"], -best[k]["resource_id"]):
            best[k] = r
    for r in rows:
        if not r["excluded"] and best[r["dataset_id"]] is not r:
            r["excluded"] = "another resource of the dataset"
    out = os.path.join(d, "candidates.csv")
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    kept = [r for r in rows if not r["excluded"]]
    print("%d GTFS resources, %d candidates (%d trips), written to %s"
          % (len(rows), len(kept), sum(r["trips"] for r in kept), out))
    from collections import Counter
    for reason, n in Counter(r["excluded"] for r in rows if r["excluded"]).most_common():
        print("  excluded, %s: %d" % (reason, n))


def territory_exclusion(row, dataset, date):
    """Why a resource is not a candidate of the whole territory (rule T1), or ''."""
    if dataset.get("type") != "public-transit":
        return "not public transit"
    if row["aggregate"]:
        return "regional aggregate"
    if row["licence"] not in LICENCES and row["resource_id"] not in MOBILITY:
        return "licence %s" % row["licence"]
    if not row["available"]:
        return "unavailable"
    if not row["permanent_url"]:
        return "no archived copy"
    if row["end_date"] and row["end_date"] < date:
        return "expired"
    if not row["trips"]:
        return "no trips"
    return ""


def exclusion(row, dataset, date):
    """Why a resource is not a candidate of the series k (a regional or urban feed with
    shapes, which does not duplicate the rail core), or ''."""
    if dataset["id"] in CORE:
        return "" if row["licence"] in LICENCES else "core: licence"
    if dataset.get("type") != "public-transit":
        return "not public transit"
    if row["title"].startswith("Agrégat"):
        return "regional aggregate (duplicates urban networks)"
    if row["licence"] not in LICENCES:
        return "licence %s" % row["licence"]
    if not row["available"]:
        return "unavailable"
    if not row["permanent_url"]:
        return "no archived copy"
    if not row["has_shapes"]:
        return "no shapes"
    if "rail" in row["modes"].split():
        return "rail (duplicates the rail core)"
    if row["end_date"] and row["end_date"] < date:
        return "expired"
    if not row["trips"]:
        return "no trips"
    return ""


# --------------------------------------------------------------------------- selection

# The city ladder (Maxime's choice, 2026-11-28; order of 2026-11-29): one network per level,
# ordered by the number of triples generated with the official mapping (the sizes in MB are
# in the same order): Lille (11.86 M) before Toulouse (12.12 M), the
# regional aggregate of Auvergne-Rhône-Alpes (60 M) before Paris (118 M); then the whole
# territory. For the challenges on shapes (C5, C7), the aggregate, with more shape points than
# Paris, weighs more: no single order fits every challenge.
CITIES = [
    (1, "Bastia (Via Bastia)", 83962),
    (2, "Niort (Tanlib)", 82352),
    (3, "Saint-Étienne (STAS)", 81023),
    (4, "Lille (Ilévia)", 81995),
    (5, "Toulouse (Tisséo)", 81678),
    (6, "Rennes (STAR)", 83281),
    (7, "Lyon (TCL)", "tcl"),
    (8, "Nantes (Naolib)", 84101),
    (9, "Auvergne-Rhône-Alpes (regional aggregate)", 78904),
    (10, "Paris (Île-de-France Mobilités)", 80921),
]
TERRITORY_LEVEL = 11
K_SERIES = [10, 50, 100]
# The stable name of every scale (Maxime, 2026-11-28): a city or a region is named, as
# GTFS-Madrid-Bench is named after Madrid; the levels stay the scales of the harness, and
# data/names/<name> is a link to <series>/<scale>. A city added later takes a
# new level, and the names already cited do not change.
NAMES = {("rail", 3): "gtfs-france-rail",
         ("cities", 1): "gtfs-bastia", ("cities", 2): "gtfs-niort",
         ("cities", 3): "gtfs-saint-etienne", ("cities", 4): "gtfs-lille",
         ("cities", 5): "gtfs-toulouse", ("cities", 6): "gtfs-rennes", ("cities", 7): "gtfs-lyon",
         ("cities", 8): "gtfs-nantes", ("cities", 9): "gtfs-auvergne-rhone-alpes",
         ("cities", 10): "gtfs-paris", ("cities", 11): "gtfs-france-territory",
         ("k", 10): "gtfs-france-k10", ("k", 50): "gtfs-france-k50", ("k", 100): "gtfs-france-k100"}


def order_key(rule, salt):
    if rule == "hash":
        return lambda r: hashlib.sha256(("%s:%s" % (salt, r["resource_id"])).encode()).hexdigest()
    if rule == "largest":
        return lambda r: (-int(r["trips"]), int(r["resource_id"]))
    if rule == "smallest":
        return lambda r: (int(r["trips"]), int(r["resource_id"]))
    if rule == "smallest-size":   # the uncompressed size of the archive (8 x its size when
        # the history of the catalogue does not record it)
        return lambda r: (int(r["uncompressed"] or 0) or 8 * int(r["filesize"] or 0), int(r["resource_id"]))
    raise SystemExit("unknown rule " + rule)


def read_candidates():
    with open(os.path.join(DATA, "catalog", "candidates.csv"), encoding="utf-8") as f:
        return list(csv.DictReader(f))


def territory(rows):
    """Scale 8 of the city ladder, the whole territory (rule T1): every GTFS resource that
    is not a regional aggregate, of a public transit dataset, under a licence of LICENCES,
    available, archived, valid at the date, with trips; in a dataset with several
    resources, the one with the most trips and the others whose networks are not all in it;
    then no feed whose networks are all in a feed with more trips already kept; the rail
    core first, and IDFM in its form without rail routes (r80921-norail)."""
    ok = [r for r in rows if r["territory_excluded"] == ""]
    # the rail core first, then by trips
    ok.sort(key=lambda r: (r["dataset_id"] not in CORE, -int(r["trips"]), int(r["resource_id"])))
    kept, per_dataset = [], {}

    def networks(r):
        nets = set(filter(None, r["networks"].split("|")))
        if feed_name(r, territory=True) in DERIVED:   # its rail networks are removed
            nets -= NORAIL_NETWORKS
        return nets
    for r in ok:
        nets = networks(r)
        seen = per_dataset.setdefault(r["dataset_id"], set())
        if nets and nets <= seen:
            continue
        if nets and any(nets <= networks(k) for k in kept):
            continue
        seen |= nets
        kept.append(r)
    return kept


def feed_name(r, territory=False):
    if r.get("feed") in MANUAL:
        return r["feed"]
    name = CORE.get(r["dataset_id"]) or "r%s" % r["resource_id"]
    if territory:   # a feed of the territory that duplicates the rail core: its derived form
        name = next((d for d, (src, _) in DERIVED.items() if src == name), name)
    return name


def archive_of(feed):
    return DERIVED[feed][0] if feed in DERIVED else feed


def cmd_select(a):
    rows = read_candidates()
    by_id = {int(r["resource_id"]): r for r in rows}
    scales = []   # (series, scale, label, [rows])
    core = sorted((r for r in rows if r["dataset_id"] in CORE and not r["excluded"]),
                  key=lambda r: list(CORE).index(r["dataset_id"]))
    scales.append(("rail", 3, "the rail core", core))
    manual = {f: dict(m, feed=f, uncompressed="0") for f, m in MANUAL.items()}
    for level, label, rid in CITIES:
        scales.append(("cities", level, label, [manual[rid] if rid in manual else by_id[rid]]))
    terr = territory(rows)
    terr += [m for m in manual.values()]   # by decision, as IDFM
    scales.append(("cities", TERRITORY_LEVEL, "the whole territory (T1)", terr))
    small = sorted((r for r in rows if r["dataset_id"] not in CORE and not r["excluded"]),
                   key=order_key("smallest-size", ""))
    for k in K_SERIES:
        scales.append(("k", k, "the %d smallest candidates (uncompressed size)" % k, small[:k]))
    feeds = {}
    for _, _, _, rs in scales:
        for r in rs:
            feeds.setdefault(feed_name(r), r)
    out = [manifest_row(r, f) for f, r in feeds.items()]
    report(scales)
    if a.dry_run:
        return
    os.makedirs(WL, exist_ok=True)
    old = {r["feed"]: r for r in read_manifest()} if os.path.exists(MANIFEST) else {}
    for r in out:   # keep the checksums of the archives already fetched
        if r["feed"] in old and old[r["feed"]]["permanent_url"] == r["permanent_url"]:
            r["sha256"] = old[r["feed"]]["sha256"]
    write_manifest(out)
    with open(SCALES, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["series", "scale", "name", "label", "feeds"])
        for series, scale, label, rs in scales:
            terr = series == "cities" and scale == TERRITORY_LEVEL
            w.writerow([series, scale, NAMES[(series, scale)], label,
                        " ".join(feed_name(r, terr) for r in rs)])


def manifest_row(r, feed):
    if feed in MANUAL:
        m = MANUAL[feed]
        return {k: m.get(k, "") for k in MANIFEST_FIELDS if k not in ("feed", "licence_spdx", "redistribute", "permanent_url")} | {
            "feed": feed, "licence_spdx": MOBILITY_SPDX, "redistribute": "no",
            "permanent_url": "", "source": "manual: %s" % m["file"]}
    return {"source": "PAN history","feed": feed, "dataset_id": r["dataset_id"],
            "resource_id": r["resource_id"], "title": r["title"], "publisher": r["publisher"],
            "licence": r["licence"],
            "licence_spdx": LICENCES.get(r["licence"]) or (MOBILITY_SPDX if r["licence"] == "mobility-licence" else ""),
            "redistribute": "yes" if r["licence"] in LICENCES else "no",
            "page_url": r["page_url"], "original_url": r["original_url"],
            "permanent_url": r["permanent_url"], "archived_at": r["archived_at"],
            "filesize": r["filesize"], "sha256": "", "trips": r["trips"],
            "has_shapes": r["has_shapes"], "networks": r["networks"]}


def report(scales):
    for series, scale, label, rs in scales:
        print("%-7s %4s  %4d feeds %8d trips %8.1f MB zip %8.1f MB unzipped  %s"
              % (series, scale, len(rs), sum(int(r["trips"]) for r in rs),
                 sum(int(r["filesize"] or 0) for r in rs) / 1e6,
                 sum(int(r["uncompressed"] or 0) for r in rs) / 1e6, label))
    union = {feed_name(r): r for _, _, _, rs in scales for r in rs}
    print("all scales: %d feeds, %.1f MB zip" % (len(union), sum(int(r["filesize"] or 0) for r in union.values()) / 1e6))


def read_manifest():
    with open(MANIFEST, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def write_manifest(rows):
    with open(MANIFEST + ".part", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=MANIFEST_FIELDS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    os.rename(MANIFEST + ".part", MANIFEST)


def read_scales():
    with open(SCALES, encoding="utf-8") as f:
        return [dict(r, feeds=r["feeds"].split()) for r in csv.DictReader(f)]


# --------------------------------------------------------------------------- fetch

def cmd_fetch(a):
    rows = read_manifest()
    zips = os.path.join(DATA, "zips")
    os.makedirs(zips, exist_ok=True)
    changed = False
    total = 0
    for r in rows:
        dest = os.path.join(zips, r["feed"] + ".zip")
        if r["feed"] in MANUAL and not os.path.exists(dest):
            src = os.path.join(DATA, MANUAL[r["feed"]]["file"])
            if not os.path.exists(src):
                print("%s: not downloaded (%s), see the manifest" % (r["feed"], r["page_url"]))
                continue
            shutil.copyfile(src, dest)
        if not os.path.exists(dest):
            total += int(r["filesize"] or 0)
            if total > a.max_bytes:
                raise SystemExit("download limit of %d bytes reached at %s" % (a.max_bytes, r["feed"]))
            print("fetch %s (%s, %.1f MB)" % (r["feed"], r["title"], int(r["filesize"] or 0) / 1e6), flush=True)
            get(r["permanent_url"], dest)
            time.sleep(a.pause)
        h = sha256(dest)
        if not r["sha256"]:
            r["sha256"] = h
            changed = True
        elif r["sha256"] != h:
            raise SystemExit("%s: SHA-256 %s, manifest %s" % (dest, h, r["sha256"]))
    if changed:
        write_manifest(rows)
        print("checksums recorded in", MANIFEST)


# --------------------------------------------------------------------------- build

def members(z):
    """The GTFS files of an archive, by base name: at its root, or in its only folder."""
    names = {}
    for info in z.infolist():
        if info.is_dir():
            continue
        base = info.filename.rsplit("/", 1)[-1].lower()
        if base.endswith(".txt") and base not in names:
            names[base] = info
    return names


def normalise_value(col, v):
    v = v.strip()
    if col in DATES and re.fullmatch(r"\d{8}", v):
        return "%s-%s-%s" % (v[:4], v[4:6], v[6:])
    return v


def read_rows(z, info, cols, enc):
    """The rows of a GTFS file in the columns cols, streamed (a large stop_times.txt is
    never held in memory): values trimmed, dates as xsd:date, blank lines dropped."""
    with z.open(info) as raw:
        text = io.TextIOWrapper(raw, encoding=enc, newline="")
        reader = csv.reader(text)
        header = [h.strip().lower() for h in next(reader, [])]
        idx = [header.index(c) if c in header else None for c in cols]
        for rec in reader:
            if not rec or all(not c.strip() for c in rec):
                continue
            yield [normalise_value(c, rec[i]) if i is not None and i < len(rec) else ""
                   for c, i in zip(cols, idx)]


def transform(table, rows, filt, state, notes):
    """The rules of build_feed that depend on other tables (state: read before)."""
    for r in rows:
        if table == "AGENCY":
            state["agencies"].append(r[0])
        elif table == "ROUTES":
            if filt == "norail" and r[5] in RAIL_TYPES:
                state["drop_routes"].add(r[0])
                continue
            if not r[1] and len(state["agencies"]) == 1:
                r[1] = state["agencies"][0]
        elif table == "TRIPS":
            if r[0] in state["drop_routes"]:
                state["drop_trips"].add(r[2])
                continue
            state["keep_shapes"].add(r[7])
        elif table in ("STOP_TIMES", "FREQUENCIES"):
            if r[0] in state["drop_trips"]:
                continue
        elif table == "SHAPES":
            if filt == "norail" and r[0] not in state["keep_shapes"]:
                continue
        elif table == "CALENDAR_DATES":
            r[2] = {"1": "1", "2": "0"}.get(r[2], r[2])
        yield r


def write_rows(path, cols, rows):
    n = 0
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(cols)
        for r in rows:
            w.writerow(r)
            n += 1
    return n


def build_feed(feed, zpath, out, filt=None):
    """One feed in the layout of GTFS-Madrid-Bench: the ten tables, their columns in the
    order of GTFS-Madrid-Bench (absent columns empty, other columns dropped, absent files
    with their header only), dates as xsd:date (YYYY-MM-DD), exception_type 1 (added) as 1
    and 2 (removed) as 0, the boolean of GTFS-Madrid-Bench; agency_id of a route filled in
    when the feed has exactly one agency (GTFS allows it to be omitted then).
    filt "norail": without the rail routes (RAIL_TYPES), their trips, the stop times and
    frequencies of these trips, and the shapes that only these trips use."""
    os.makedirs(out + ".part", exist_ok=True)
    notes = []
    with zipfile.ZipFile(zpath) as z:
        files = members(z)
        state = {"agencies": [], "drop_routes": set(), "drop_trips": set(), "keep_shapes": set()}
        first = ("AGENCY", "ROUTES", "TRIPS")
        for table in first + tuple(t for t in TABLES if t not in first):
            gtfs_file, cols = TABLES[table]
            path = os.path.join(out + ".part", table + ".csv")
            if gtfs_file not in files:
                notes.append("%s: absent" % gtfs_file)
                write_rows(path, cols, [])
                continue
            for enc in ("utf-8-sig", "cp1252"):
                try:
                    n = write_rows(path, cols, transform(table, read_rows(z, files[gtfs_file], cols, enc),
                                                         filt, state, notes))
                    break
                except UnicodeDecodeError:   # read again as CP-1252, from a clean state
                    for k in {"AGENCY": ["agencies"], "ROUTES": ["drop_routes"],
                              "TRIPS": ["drop_trips", "keep_shapes"]}.get(table, []):
                        state[k] = type(state[k])()
                    continue
            if enc != "utf-8-sig":
                notes.append("%s: %s" % (gtfs_file, enc))
            if filt and table in ("ROUTES", "TRIPS"):
                notes.append("%s: %s, %d %s removed" % (filt, gtfs_file, len(
                    state["drop_routes" if table == "ROUTES" else "drop_trips"]), table.lower()))
    with open(os.path.join(out + ".part", "NOTES.txt"), "w", encoding="utf-8") as f:
        f.write("".join(n + "\n" for n in notes))
    if os.path.exists(out):
        shutil.rmtree(out)
    os.rename(out + ".part", out)


def cmd_build(a):
    rows = {r["feed"]: r for r in read_manifest()}
    feeds_dir = os.path.join(DATA, "feeds")
    for f in list(rows) + list(DERIVED):
        z = os.path.join(DATA, "zips", archive_of(f) + ".zip")
        out = os.path.join(feeds_dir, f)
        if not os.path.exists(z):
            continue
        if a.force or not os.path.exists(out):
            print("build", f, flush=True)
            build_feed(f, z, out, DERIVED.get(f, (None, None))[1])
    for sc in read_scales():
        if a.series and sc["series"] not in a.series:
            continue
        build_scale(sc["series"], sc["scale"], sc["feeds"])
        link_name(sc)


def write_feeds_csv(d, feeds):
    """FEEDS.csv: one row per feed, its name, then the location of each of its tables (the
    absolute path of TABLE-<feed>.csv on this machine), as the catalogue of the Access Point
    gives the location of each feed (challenge C1)."""
    with open(os.path.join(d, "FEEDS.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["feed"] + [t.lower() for t in TABLES])
        for x in feeds:
            w.writerow([x] + [os.path.join(os.path.abspath(d), "%s-%s.csv" % (t, x)) for t in TABLES])


def link_name(sc):
    """data/names/<name>: a link to <series>/<scale> (NAMES)."""
    d = os.path.join(DATA, "names")
    os.makedirs(d, exist_ok=True)
    link = os.path.join(d, sc["name"])
    if os.path.lexists(link):
        os.remove(link)
    os.symlink(os.path.join("..", sc["series"], sc["scale"]), link)


def build_scale(series, scale, feeds):
    """<series>/<scale>/: TABLE-<feed>.csv (symbolic links to feeds/<feed>/TABLE.csv) and
    FEEDS.csv (write_feeds_csv), the layout of the workload gtfs-feeds; concat/TABLE.csv, the same rows
    concatenated in the order of FEEDS.csv, a first column feed_id."""
    d = os.path.join(DATA, series, str(scale))
    missing = [f for f in feeds if not os.path.isdir(os.path.join(DATA, "feeds", f))]
    if missing:
        print("%s %s: %d feeds not built (%s)" % (series, scale, len(missing), " ".join(missing[:5])))
        return
    if os.path.exists(d):
        shutil.rmtree(d)
    os.makedirs(os.path.join(d, "concat"))
    write_feeds_csv(d, feeds)
    for table, (_, cols) in TABLES.items():
        with open(os.path.join(d, "concat", table + ".csv"), "w", newline="", encoding="utf-8") as out:
            w = csv.writer(out, lineterminator="\n")
            w.writerow(["feed_id"] + cols)
            for feed in feeds:
                src = os.path.join(DATA, "feeds", feed, table + ".csv")
                os.symlink(os.path.relpath(src, d), os.path.join(d, "%s-%s.csv" % (table, feed)))
                with open(src, newline="", encoding="utf-8") as f:
                    rd = csv.reader(f)
                    next(rd)
                    for rec in rd:
                        w.writerow([feed] + rec)
    print("%s %s: %d feeds" % (series, scale, len(feeds)), flush=True)


# --------------------------------------------------------------------------- stats

def cmd_stats(a):
    out = []
    for f in [r["feed"] for r in read_manifest()] + list(DERIVED):
        r = {"feed": f}
        d = os.path.join(DATA, "feeds", f)
        if not os.path.isdir(d):
            continue
        for table in TABLES:
            p = os.path.join(d, table + ".csv")
            with open(p, encoding="utf-8", newline="") as f:
                n = sum(1 for _ in csv.reader(f)) - 1
            out.append({"feed": r["feed"], "table": table, "rows": n, "bytes": os.path.getsize(p)})
    path = os.path.join(WL, "stats.csv")
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["feed", "table", "rows", "bytes"], lineterminator="\n")
        w.writeheader()
        w.writerows(out)
    print("written", path)
    per_feed = {}
    for x in out:
        per_feed.setdefault(x["feed"], []).append(x)
    for sc in read_scales():
        rows = [x for f in sc["feeds"] for x in per_feed.get(f, [])]
        if len({x["feed"] for x in rows}) < len(sc["feeds"]):
            print("%s %s: feeds not built" % (sc["series"], sc["scale"]))
            continue
        per = {}
        for x in rows:
            per[x["table"]] = per.get(x["table"], 0) + x["rows"]
        print("%-7s %4s %4d feeds %9.1f MB  %s" % (sc["series"], sc["scale"], len(sc["feeds"]),
                                                  sum(x["bytes"] for x in rows) / 1e6,
                                                  " ".join("%s=%d" % kv for kv in sorted(per.items()))))


def cmd_unpack_catalog(a):
    """snapshot/catalog/ into data/catalog/ (the catalogue, its records, the candidates)."""
    import tarfile
    src = os.path.join(WL, "catalog")
    d = os.path.join(DATA, "catalog")
    os.makedirs(d, exist_ok=True)
    for name in ("datasets-%s.json" % a.date, "candidates.csv"):
        if not os.path.exists(os.path.join(d, name)):
            shutil.copyfile(os.path.join(src, name), os.path.join(d, name))
    if not os.path.isdir(os.path.join(d, "datasets")):
        with tarfile.open(os.path.join(src, "datasets-%s.tar.xz" % a.date)) as t:
            t.extractall(d, filter="data")
    print("catalogue of %s in %s" % (a.date, d))


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("step", choices=["unpack-catalog", "catalog", "candidates", "select", "fetch",
                                    "build", "stats", "all"])
    p.add_argument("--date", default="2026-11-28", help="date of the catalogue snapshot")
    p.add_argument("--pause", type=float, default=0.3, help="seconds between two requests")
    p.add_argument("--dry-run", action="store_true", help="select: print, do not write")
    p.add_argument("--series", nargs="*", help="build: only these series (rail, cities, k)")
    p.add_argument("--max-bytes", type=int, default=2_000_000_000, help="fetch: download limit")
    p.add_argument("--force", action="store_true", help="build: rebuild the feeds")
    a = p.parse_args()
    if a.step == "all":
        for step in (cmd_unpack_catalog, cmd_fetch, cmd_build, cmd_stats):
            step(a)
    else:
        globals()["cmd_" + a.step.replace("-", "_")](a)


if __name__ == "__main__":
    main()
