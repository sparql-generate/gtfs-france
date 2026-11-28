#!/usr/bin/env python3
"""GTFS France: a DCAT and VoID description of the snapshot, from the manifest, the scales
and the statistics (workloads/gtfs-france/{manifest,scales,stats}.csv), written to
workloads/gtfs-france/gtfs-france.dcat.ttl.

- the snapshot is a dcat:Dataset, with one dcat:Distribution per archive: its permanent URL
  (dcat:downloadURL) or, for an archive downloaded from an account, its page (dcat:accessURL),
  its size, its SHA-256 (spdx:checksum), its licence and its producer (prov:wasAttributedTo);
  the archives under the Licence Mobilités are marked as not redistributed;
- every scale is a dcat:Dataset of its own, part of the snapshot (dct:isPartOf), with the feeds
  it holds (dct:hasPart) and its rows per table (void:Dataset, void:entities: the rows of the
  normalised tables).

Usage: python3 -I scripts/gtfs_france_dcat.py
"""
import csv
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import gtfs_france as G  # noqa: E402

BASE = "https://w3id.org/kgc-bench/gtfs-france/2026-11-28/"   # TODO: register the w3id
LICENCES = {
    "ODbL-1.0": "https://opendatacommons.org/licenses/odbl/1-0/",
    "etalab-2.0": "https://www.etalab.gouv.fr/wp-content/uploads/2017/04/ETALAB-Licence-Ouverte-v2.0.pdf",
    "etalab-1.0": "https://www.etalab.gouv.fr/licence-ouverte-open-licence",
    G.MOBILITY_SPDX: "https://data.grandlyon.com/portail/fr/assets/licences/Licence_mobilit%C3%A9s_V_02_2021.pdf",
}


def lit(v, dt=None):
    s = str(v).replace("\\", "\\\\").replace('"', '\\"')
    return '"%s"' % s + ("^^xsd:%s" % dt if dt else "")


def main():
    manifest = list(csv.DictReader(open(G.MANIFEST, encoding="utf-8")))
    scales = G.read_scales()
    stats = {}
    for r in csv.DictReader(open(os.path.join(G.WL, "stats.csv"), encoding="utf-8")):
        stats.setdefault(r["feed"], {})[r["table"]] = int(r["rows"])
    out = ["@prefix dcat: <http://www.w3.org/ns/dcat#> .",
           "@prefix dct: <http://purl.org/dc/terms/> .",
           "@prefix void: <http://rdfs.org/ns/void#> .",
           "@prefix prov: <http://www.w3.org/ns/prov#> .",
           "@prefix spdx: <http://spdx.org/rdf/terms#> .",
           "@prefix foaf: <http://xmlns.com/foaf/0.1/> .",
           "@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .",
           "@prefix : <%s> ." % BASE, ""]
    out.append(":snapshot a dcat:Dataset ;\n"
               "  dct:title \"GTFS France, snapshot of 2026-11-28\"@en ;\n"
               "  dct:description \"Real GTFS feeds of the French National Access Point for transport data "
               "(transport.data.gouv.fr), in the layout of GTFS-Madrid-Bench, for the benchmark kgc-bench.\"@en ;\n"
               "  dct:issued \"2026-11-28\"^^xsd:date ;\n"
               "  dct:source <https://transport.data.gouv.fr/api/datasets> ;\n"
               "  dct:license <%s> ;\n"
               "  dcat:distribution %s ." % (LICENCES["ODbL-1.0"],
                                              ", ".join(":archive-%s" % r["feed"] for r in manifest)))
    for r in manifest:
        url = r["permanent_url"]
        lines = [":archive-%s a dcat:Distribution ;" % r["feed"],
                 "  dct:title %s ;" % lit(r["title"]),
                 "  dcat:mediaType <https://www.iana.org/assignments/media-types/application/zip> ;",
                 "  dcat:byteSize %s ;" % lit(r["filesize"] or 0, "nonNegativeInteger"),
                 "  spdx:checksum [ a spdx:Checksum ; spdx:algorithm spdx:checksumAlgorithm_sha256 ; "
                 "spdx:checksumValue %s ] ;" % lit(r["sha256"], "hexBinary"),
                 "  dct:license <%s> ;" % LICENCES.get(r["licence_spdx"], r["licence_spdx"]),
                 "  prov:wasAttributedTo [ a foaf:Organization ; foaf:name %s ] ;" % lit(r["publisher"]),
                 "  dct:source <%s> ;" % (r["page_url"] or r["original_url"]),
                 "  dct:created %s ;" % lit(r["archived_at"])]
        lines.append("  dcat:downloadURL <%s> ;" % url if url else "  dcat:accessURL <%s> ;" % r["page_url"])
        if r["redistribute"] != "yes":
            lines.append("  dct:accessRights \"not redistributed: Licence Mobilités; download from the producer\"@en ;")
        lines[-1] = lines[-1][:-2] + " ."
        out.append("\n".join(lines))
    for sc in scales:
        rows = {}
        for f in sc["feeds"]:
            for t, n in stats.get(f, {}).items():
                rows[t] = rows.get(t, 0) + n
        name = ":scale-%s-%s" % (sc["series"], sc["scale"])
        lines = ["%s a dcat:Dataset, void:Dataset ;" % name,
                 "  dct:title %s ;" % lit("%s %s: %s" % (sc["series"], sc["scale"], sc["label"])),
                 "  dct:isPartOf :snapshot ;",
                 "  dct:hasPart %s ;" % ", ".join(":archive-%s" % G.archive_of(f) for f in sc["feeds"]),
                 "  void:entities %s ." % lit(sum(rows.values()), "integer")]
        out.append("\n".join(lines))
    path = os.path.join(G.WL, "gtfs-france.dcat.ttl")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n\n".join(out) + "\n")
    print("written", path)


if __name__ == "__main__":
    main()
