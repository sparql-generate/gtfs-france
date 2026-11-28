#!/usr/bin/env python3
"""GTFS France: the facts of the data that the challenges rest on, measured on the
normalised feeds (data/gtfs-france/feeds/) and on the archives and the catalogue
(data/gtfs-france/zips/, catalog/). Writes workloads/gtfs-france/facts.json.

  shapes      per feed: shapes, points, points of the longest shape, the shapes whose rows
              are not in the order of shape_pt_sequence (an RDF list or a WKT line in the
              order of the file is then not the shape), the shapes whose rows are not
              contiguous, and the pairs of rows of the join of SHAPES with itself on
              (feed, shape_id) (sum of n^2 over the shapes)
  stop_times  the trips whose rows are not in the order of stop_sequence (the first and
              the last stop of a trip are then not its first and last rows)
  schema      per GTFS file and per column of GTFS-Madrid-Bench, the feeds that lack it
              (read from the headers of the archives)
  catalogue   the JSON objects of the catalogue whose keys are data: issues_count (keys:
              issue types), networks_start_end_dates and feed_start_dates (keys: networks)

Usage: python3 -I scripts/gtfs_france_facts.py [--feeds f1 f2 ...]
"""
import argparse
import csv
import io
import json
import os
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import gtfs_france as G  # noqa: E402

csv.field_size_limit(1 << 30)


def shapes_facts(path):
    """One pass over SHAPES.csv: points per shape, order and contiguity."""
    last_seq, last_shape, closed = {}, None, set()
    n, unordered, broken = {}, set(), set()
    with open(path, newline="", encoding="utf-8") as f:
        rd = csv.reader(f)
        next(rd)
        for r in rd:
            sid = r[0]
            try:
                seq = float(r[3])
            except ValueError:
                seq = None
            if sid != last_shape:
                if last_shape is not None:
                    closed.add(last_shape)
                if sid in closed:
                    broken.add(sid)
                last_shape = sid
            n[sid] = n.get(sid, 0) + 1
            if seq is not None and sid in last_seq and seq < last_seq[sid]:
                unordered.add(sid)
            if seq is not None:
                last_seq[sid] = seq
    return {"shapes": len(n), "points": sum(n.values()), "max_points": max(n.values(), default=0),
            "unordered": len(unordered), "non_contiguous": len(broken),
            "self_join_pairs": sum(v * v for v in n.values())}


def stop_times_facts(path):
    last, unordered, trips = {}, set(), set()
    with open(path, newline="", encoding="utf-8") as f:
        rd = csv.reader(f)
        next(rd)
        for r in rd:
            t = r[0]
            trips.add(t)
            try:
                s = int(r[4])
            except ValueError:
                continue
            if t in last and s < last[t]:
                unordered.add(t)
            last[t] = s
    return {"trips": len(trips), "unordered_trips": len(unordered)}


def schema_facts(feeds):
    missing_files, missing_cols, n = {}, {}, 0
    for feed in feeds:
        z = os.path.join(G.DATA, "zips", G.archive_of(feed) + ".zip")
        if not os.path.exists(z):
            continue
        n += 1
        with zipfile.ZipFile(z) as zf:
            files = G.members(zf)
            for table, (name, cols) in G.TABLES.items():
                if name not in files:
                    missing_files[name] = missing_files.get(name, 0) + 1
                    continue
                with zf.open(files[name]) as raw:
                    head = io.TextIOWrapper(raw, encoding="utf-8-sig", errors="replace").readline()
                header = {h.strip().lower() for h in next(csv.reader([head]), [])}
                for c in cols:
                    if c not in header:
                        k = "%s.%s" % (name, c)
                        missing_cols[k] = missing_cols.get(k, 0) + 1
    return {"feeds": n, "missing_files": dict(sorted(missing_files.items())),
            "missing_columns": dict(sorted(missing_cols.items(), key=lambda kv: -kv[1]))}


def catalogue_facts(feeds):
    """Keys that are data in the records of the catalogue (the resources of the feeds)."""
    wanted = {G.archive_of(f) for f in feeds}
    issue_types, networks, objects = set(), set(), 0
    d = os.path.join(G.DATA, "catalog", "datasets")
    for name in sorted(os.listdir(d)):
        x = json.load(open(os.path.join(d, name), encoding="utf-8"))
        for r in x.get("resources", []):
            if G.feed_name({"dataset_id": x["id"], "resource_id": r["id"]}) not in wanted:
                continue
            m = r.get("metadata") or {}
            for key, target in (("issues_count", issue_types),
                                ("networks_start_end_dates", networks),
                                ("feed_start_dates", networks)):
                if isinstance(m.get(key), dict):
                    objects += 1
                    target.update(m[key])
    return {"objects_keyed_by_data": objects, "issue_types": sorted(issue_types),
            "networks": len(networks)}


def aggregate_only_networks():
    """The networks named by a regional aggregate and by no feed of the territory (scale 9
    of the cities): missing from the territory. By name: an upper bound, the names of a
    network differing between feeds."""
    cand = list(csv.DictReader(open(os.path.join(G.DATA, "catalog", "candidates.csv"), encoding="utf-8")))
    terr = next(r for r in csv.DictReader(open(G.SCALES, encoding="utf-8"))
                if r["series"] == "cities" and int(r["scale"]) == G.TERRITORY_LEVEL)["feeds"].split()
    terr = {G.archive_of(f) for f in terr}
    names = set()
    for r in cand:
        if G.feed_name(r) in terr:
            names.update(filter(None, r["networks"].split("|")))
    out = {}
    for r in cand:
        if r["aggregate"] == "True":
            only = sorted(n for n in filter(None, r["networks"].split("|")) if n not in names)
            out[r["title"]] = only
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--feeds", nargs="*", help="default: every feed built")
    a = ap.parse_args()
    # default: the feeds of the manifest and their derived forms (not every directory built)
    feeds = a.feeds or sorted([r["feed"] for r in G.read_manifest()] + list(G.DERIVED))
    out = {"shapes": {}, "stop_times": {}}
    for f in feeds:
        d = os.path.join(G.DATA, "feeds", f)
        if not os.path.isdir(d):
            continue
        s = shapes_facts(os.path.join(d, "SHAPES.csv"))
        if s["shapes"]:
            out["shapes"][f] = s
        out["stop_times"][f] = stop_times_facts(os.path.join(d, "STOP_TIMES.csv"))
    out["schema"] = schema_facts(feeds)
    out["catalogue"] = catalogue_facts(feeds)
    out["aggregate_only_networks"] = aggregate_only_networks()
    sh = out["shapes"].values()
    out["summary"] = {
        "feeds": len(out["stop_times"]),
        "feeds_with_shapes": len(out["shapes"]),
        "shapes": sum(x["shapes"] for x in sh),
        "points": sum(x["points"] for x in sh),
        "max_points": max((x["max_points"] for x in sh), default=0),
        "unordered_shapes": sum(x["unordered"] for x in sh),
        "feeds_with_unordered_shapes": sum(1 for x in sh if x["unordered"]),
        "non_contiguous_shapes": sum(x["non_contiguous"] for x in sh),
        "self_join_pairs": sum(x["self_join_pairs"] for x in sh),
        "trips": sum(x["trips"] for x in out["stop_times"].values()),
        "unordered_trips": sum(x["unordered_trips"] for x in out["stop_times"].values()),
        "feeds_with_unordered_trips": sum(1 for x in out["stop_times"].values() if x["unordered_trips"]),
        "aggregate_only_networks": sum(len(v) for v in out["aggregate_only_networks"].values()),
    }
    path = os.path.join(G.WL, "facts.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print(json.dumps(out["summary"], indent=1))
    print("written", path)


if __name__ == "__main__":
    main()
