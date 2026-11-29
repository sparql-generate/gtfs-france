#!/usr/bin/env python3
"""The inhabitants that each feed serves, for the maps and the site (optional data).

    python3 scripts/population.py BASE_RT.ods [--out snapshot/population.csv]

BASE_RT.ods is the base of the transport authorities of Cerema, "Liste et composition des
autorités organisatrices de la mobilité (AOM)" (data.gouv.fr, ODbL), downloaded by hand once the
maintainer has approved it (data/manual/, not in git; the 2026 edition is base-rt-2026.ods,
SHA-256 b399fe7b8c8948f4f4d19bce452760b55084b56450daf2b4bd8431c099507711). Its sheet of the
authorities (RT_2026_AOM) gives, for each one, its SIREN ("N° SIREN AOM") and the population of
its territory ("Population totale de L'AOM 2026 (DGCL)", the total population that the DGCL
uses; a municipal population column is taken when an edition has one). The records of the catalogue of the snapshot
(snapshot/catalog/datasets-*.tar.xz) give the legal owners of each dataset, with the SIREN of
each transport authority. A feed gets the sum of the populations of the authorities that own its
dataset; a feed owned by regions or by the State (the rail core) gets none.

Standard library only (the ODS file is a zip of XML). Writes feed, sirens, authorities,
populations (one per SIREN, so that a set of feeds counts each authority once), population,
source. snapshot/population.csv is a database derived from an ODbL database: it is under the
ODbL, with the attribution of DATA-LICENCES.md.
"""
import argparse
import csv
import glob
import io
import json
import os
import re
import tarfile
import xml.etree.ElementTree as ET
import zipfile

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
NS = {"table": "urn:oasis:names:tc:opendocument:xmlns:table:1.0",
      "text": "urn:oasis:names:tc:opendocument:xmlns:text:1.0",
      "office": "urn:oasis:names:tc:opendocument:xmlns:office:1.0"}
T = "{%s}" % NS["table"]
SOURCE = "Cerema, Liste et composition des AOM, ODbL"


def ods_sheets(path):
    """{sheet name: [[cell text, ...], ...]} of an ODS file (repeated cells and rows expanded,
    trailing empty cells dropped)."""
    with zipfile.ZipFile(path) as z:
        root = ET.fromstring(z.read("content.xml"))
    out = {}
    for t in root.iter(T + "table"):
        rows = []
        for r in t.iter(T + "table-row"):
            cells = []
            for c in r:
                if c.tag not in (T + "table-cell", T + "covered-table-cell"):
                    continue
                n = int(c.get(T + "number-columns-repeated", "1"))
                v = c.get("{%s}value" % NS["office"])
                txt = " ".join("".join(p.itertext()) for p in c.findall("text:p", NS)).strip()
                cells += [txt or (v or "")] * min(n, 200)
            while cells and not cells[-1]:
                cells.pop()
            rep = int(r.get(T + "number-rows-repeated", "1"))
            if cells:
                rows += [cells] * min(rep, 10)
        out[t.get(T + "name")] = rows
    return out


def norm(s):
    return re.sub(r"\s+", " ", (s or "").lower()).strip()


def authorities(sheets):
    """{siren: (name, population)} from the sheet of the list of authorities: the first sheet with
    a header row that has a SIREN column and a population column (municipal or total)."""
    for name, rows in sheets.items():
        for i, row in enumerate(rows[:30]):
            h = [norm(c) for c in row]
            si = next((k for k, c in enumerate(h) if "siren" in c and "membre" not in c and "commune" not in c), None)
            pi = next((k for k, c in enumerate(h) if "population" in c and ("municipale" in c or "totale" in c)), None)
            ni = next((k for k, c in enumerate(h) if c.startswith("nom") and "commune" not in c), None)
            if si is None or pi is None:
                continue
            out = {}
            for r in rows[i + 1:]:
                if len(r) <= max(si, pi):
                    continue
                siren = re.sub(r"\D", "", r[si])
                try:
                    pop = int(float(r[pi].replace(" ", "").replace(" ", "").replace(",", ".")))
                except ValueError:
                    continue
                if len(siren) == 9:
                    out[siren] = (r[ni] if ni is not None and ni < len(r) else "", pop)
            if out:
                return out
    raise SystemExit("no sheet with a SIREN and a population column")


def owners(root=ROOT):
    """{dataset id: [siren of a transport authority, ...]} from the records of the catalogue."""
    arch = sorted(glob.glob(os.path.join(root, "snapshot", "catalog", "datasets-*.tar.xz")))
    out = {}
    if not arch:
        return out
    with tarfile.open(arch[-1]) as t:
        for m in t.getmembers():
            if m.isfile() and m.name.endswith(".json"):
                d = json.load(io.TextIOWrapper(t.extractfile(m), encoding="utf-8"))
                out[d["id"]] = [o.get("siren") for o in d.get("legal_owners") or [] if o.get("type") == "aom" and o.get("siren")]
    return out


def feeds_population(manifest, owned, auth):
    """[(feed, sirens, names, population)] of the feeds owned by transport authorities only."""
    out = []
    for r in manifest:
        sirens = owned.get(r["dataset_id"]) or []
        if sirens and all(s in auth for s in sirens):
            out.append((r["feed"], sirens, [auth[s][0] for s in sirens], sum(auth[s][1] for s in sirens)))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("ods", help="the base of the transport authorities of Cerema (.ods)")
    ap.add_argument("--out", default=os.path.join(ROOT, "snapshot", "population.csv"))
    a = ap.parse_args(argv)
    auth = authorities(ods_sheets(a.ods))
    with open(os.path.join(ROOT, "snapshot", "manifest.csv"), newline="", encoding="utf-8") as f:
        manifest = list(csv.DictReader(f))
    rows = feeds_population(manifest, owners(), auth)
    with open(a.out, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["feed", "sirens", "authorities", "populations", "population", "source"])
        for feed, sirens, names, pop in rows:
            # populations: one per SIREN, in the order of sirens, so that a set of feeds counts
            # each authority once (site_model.scale_population)
            w.writerow([feed, " ".join(sirens), "; ".join(names), " ".join(str(auth[s][1]) for s in sirens),
                        pop, "%s (%s)" % (SOURCE, os.path.basename(a.ods))])
    print("%d authorities, %d feeds with a population -> %s" % (len(auth), len(rows), a.out))


if __name__ == "__main__":
    main()
