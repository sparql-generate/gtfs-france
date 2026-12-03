#!/usr/bin/env python3
"""GTFS France: the expected outputs of the challenges that no RML mapping expresses,
computed by a reference program (plain Python, no mapping engine), as N-Triples, under
data/<series>/<scale>/expected/.

  geometry     (C2) per shape, its geometry: a GeoSPARQL LINESTRING of its points in the
               order of shape_pt_sequence (GTFS does not order the rows of shapes.txt)
  trip-bounds  (C2) per trip, the departure time of its stop time of lowest stop_sequence
               and the arrival time of the one of highest stop_sequence
  stops        (C1) the stops of every feed of FEEDS.csv, read from STOPS-<feed>.csv: a part
               of the output of gtfs-france-<series>-feeds (the stops with a name, their name)
  issues       (C3) per resource of the catalogue, one DQV quality measurement per member
               of issues_count (the member name is the issue type), and per member of
               networks_start_end_dates (the member name is the network) its period; the
               input, the records of the resources of the scale, is written next to it
               (CATALOG.json)

The IRIs are those of the mapping of GTFS France (http://transport.linkeddata.es/<feed>/...),
built as RML builds an IRI from a template (the IRI-safe form of every value).
(C1, a source whose location is a value, has the output of gtfs-france-<series>-feeds.)

Usage: python3 -m gtfs_france.expected <challenge> <series> <scale>
       python3 -m gtfs_france.expected fingerprints   (expected/fingerprints.csv)
"""
import csv
import json
import os
import sys

from gtfs_france import snapshot as G

csv.field_size_limit(1 << 30)
BASE = "http://transport.linkeddata.es/"
GEO = "http://www.opengis.net/ont/geosparql#"
EX = "http://example.org/gtfs-france#"
DQV = "http://www.w3.org/ns/dqv#"
XSD = "http://www.w3.org/2001/XMLSchema#"
RDF_TYPE = "http://www.w3.org/1999/02/22-rdf-syntax-ns#type"
PAN = "https://transport.data.gouv.fr/"
UNRESERVED = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~")


def iri_safe(v):
    """The IRI-safe form of a value (R2RML, RML-Core): every character that is not in
    iunreserved percent-encoded, as UTF-8 octets; non-ASCII ucschar kept."""
    out = []
    for ch in v:
        if ch in UNRESERVED or (ord(ch) > 0x7F and not (0xD800 <= ord(ch) <= 0xDFFF)
                                and ord(ch) not in (0xFFFE, 0xFFFF)):
            out.append(ch)
        else:
            out.extend("%%%02X" % b for b in ch.encode("utf-8"))
    return "".join(out)


def lit(v, datatype=None):
    s = v.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\r", "\\r")
    return '"%s"' % s + ("^^<%s>" % datatype if datatype else "")


def rows(path):
    with open(path, newline="", encoding="utf-8") as f:
        rd = csv.reader(f)
        header = next(rd)
        for r in rd:
            yield dict(zip(header, r))


def number(v):
    try:
        return float(v)
    except ValueError:
        return None


def geometry(concat, out):
    shapes = {}
    for r in rows(os.path.join(concat, "SHAPES.csv")):
        seq = number(r["shape_pt_sequence"])
        if seq is None or not r["shape_pt_lat"] or not r["shape_pt_lon"]:
            continue
        shapes.setdefault((r["feed_id"], r["shape_id"]), []).append((seq, r["shape_pt_lon"], r["shape_pt_lat"]))
    n = 0
    for (feed, sid), pts in sorted(shapes.items()):
        pts.sort(key=lambda p: p[0])
        s = "<%s%s/metro/shape/%s>" % (BASE, iri_safe(feed), iri_safe(sid))
        g = "<%s%s/metro/shape/%s/geometry>" % (BASE, iri_safe(feed), iri_safe(sid))
        wkt = "LINESTRING(%s)" % ", ".join("%s %s" % (lon, lat) for _, lon, lat in pts)
        out.write("%s <%shasGeometry> %s .\n%s <%sasWKT> %s .\n" % (s, GEO, g, g, GEO, lit(wkt, GEO + "wktLiteral")))
        n += 2
    return n


def trip_bounds(concat, out):
    first, last = {}, {}
    for r in rows(os.path.join(concat, "STOP_TIMES.csv")):
        try:
            seq = int(r["stop_sequence"])
        except ValueError:
            continue
        k = (r["feed_id"], r["trip_id"])
        if k not in first or seq < first[k][0]:
            first[k] = (seq, r["departure_time"])
        if k not in last or seq > last[k][0]:
            last[k] = (seq, r["arrival_time"])
    n = 0
    for k in sorted(first):
        t = "<%s%s/metro/trips/%s>" % (BASE, iri_safe(k[0]), iri_safe(k[1]))
        if first[k][1]:
            out.write("%s <%sfirstDeparture> %s .\n" % (t, EX, lit(first[k][1])))
            n += 1
        if last[k][1]:
            out.write("%s <%slastArrival> %s .\n" % (t, EX, lit(last[k][1])))
            n += 1
    return n


def stops(d, out):
    n = 0
    feeds = feed_names(d)
    for feed in feeds:
        for r in rows(os.path.join(d, "STOPS-%s.csv" % feed)):
            if not r["stop_name"]:
                continue
            s = "<%s%s/metro/stops/%s>" % (BASE, iri_safe(feed), iri_safe(r["stop_id"]))
            out.write("%s <%s> <http://vocab.gtfs.org/terms#Stop> .\n%s <http://xmlns.com/foaf/0.1/name> %s .\n"
                      % (s, RDF_TYPE, s, lit(r["stop_name"])))
            n += 2
    return n


def feed_names(d):
    """The feeds of a scale: the first column of its FEEDS.csv (the other columns, since the
    layout of gtfs-feeds, are the locations of the tables of the feed)."""
    with open(os.path.join(d, "FEEDS.csv"), newline="", encoding="utf-8") as f:
        return [row[0] for row in list(csv.reader(f))[1:] if row]


def catalogue_records(feeds):
    """The records of the resources of the feeds, from the catalogue's dataset records."""
    wanted = {G.archive_of(f) for f in feeds}
    recs = []
    d = os.path.join(G.DATA, "catalog", "datasets")
    for name in sorted(os.listdir(d)):
        x = json.load(open(os.path.join(d, name), encoding="utf-8"))
        for r in x.get("resources", []):
            if G.feed_name({"dataset_id": x["id"], "resource_id": r["id"]}) in wanted:
                recs.append({"dataset": x["id"], "id": r["id"], "metadata": {
                    k: (r.get("metadata") or {}).get(k)
                    for k in ("issues_count", "networks_start_end_dates")}})
    return recs


def issues(records, out):
    n = 0
    for rec in records:
        res = "<%sresources/%s>" % (PAN, rec["id"])
        for issue, count in sorted((rec["metadata"].get("issues_count") or {}).items()):
            m = "<%sresources/%s#issues-%s>" % (PAN, rec["id"], iri_safe(issue))
            out.write("%s <%s> <%sQualityMeasurement> .\n" % (m, RDF_TYPE, DQV))
            out.write("%s <%scomputedOn> %s .\n" % (m, DQV, res))
            out.write("%s <%sisMeasurementOf> <%svalidator#%s> .\n" % (m, DQV, PAN, iri_safe(issue)))
            out.write("%s <%svalue> %s .\n" % (m, DQV, lit(str(count), XSD + "integer")))
            n += 4
        for net, period in sorted((rec["metadata"].get("networks_start_end_dates") or {}).items()):
            p = "<%sresources/%s#network-%s>" % (PAN, rec["id"], iri_safe(net))
            out.write("%s <%snetworkName> %s .\n" % (p, EX, lit(net)))
            n += 1
            for k, pred in (("start_date", "startDate"), ("end_date", "endDate")):
                if (period or {}).get(k):
                    out.write("%s <%s%s> %s .\n" % (p, EX, pred, lit(period[k], XSD + "date")))
                    n += 1
    return n


def fingerprints(out_path):
    """expected/fingerprints.csv: per scale and challenge, the number of triples and the
    normalised fingerprint of the expected output (harness.rdfcompare.digest of kgc-bench,
    normalise=True), for every expected output present under the data; the outputs
    themselves are not versioned. Returns the rows."""
    from harness import rdfcompare
    rows = []
    for series in ("rail", "cities", "k"):
        d = os.path.join(G.DATA, series)
        if not os.path.isdir(d):
            continue
        for scale in sorted(os.listdir(d), key=lambda x: (len(x), x)):
            e = os.path.join(d, scale, "expected")
            for name in sorted(os.listdir(e)) if os.path.isdir(e) else []:
                if name.endswith(".nt"):
                    r = rdfcompare.digest(os.path.join(e, name), normalise=True)
                    rows.append([series, scale, name[:-3], r["quads"], r["sha256"]])
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["series", "scale", "challenge", "triples", "sha256"])
        w.writerows(rows)
    return rows


def main():
    if sys.argv[1:2] == ["fingerprints"]:
        rows = fingerprints(os.path.join(G.ROOT, "expected", "fingerprints.csv"))
        print("%d fingerprints in expected/fingerprints.csv" % len(rows))
        return
    if len(sys.argv) != 4 or sys.argv[1] not in ("geometry", "trip-bounds", "issues", "stops"):
        raise SystemExit(__doc__)
    challenge, series, scale = sys.argv[1:]
    d = os.path.join(G.DATA, series, scale)
    os.makedirs(os.path.join(d, "expected"), exist_ok=True)
    path = os.path.join(d, "expected", challenge + ".nt")
    with open(path + ".part", "w", encoding="utf-8") as out:
        if challenge == "geometry":
            n = geometry(os.path.join(d, "concat"), out)
        elif challenge == "trip-bounds":
            n = trip_bounds(os.path.join(d, "concat"), out)
        elif challenge == "stops":
            n = stops(d, out)
        else:
            feeds = feed_names(d)
            recs = catalogue_records(feeds)
            with open(os.path.join(d, "CATALOG.json"), "w", encoding="utf-8") as f:
                json.dump(recs, f, ensure_ascii=False, indent=1)
            n = issues(recs, out)
    os.replace(path + ".part", path)
    print("%s %s %s: %d triples, %s" % (challenge, series, scale, n, path))


if __name__ == "__main__":
    main()
