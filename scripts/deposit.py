#!/usr/bin/env python3
"""Build the files of the Zenodo deposit of a snapshot (the redistributable feeds, normalised).

    python3 scripts/deposit.py FEEDS_DIR OUT_DIR [--date 2026-11-28] [--base data/manual/base-rt-2026.ods]

FEEDS_DIR holds one folder of normalised tables per feed (data/gtfs-france/feeds of kgc-bench).
Only the feeds of the manifest with redistribute = yes are archived (ODbL and Licence Ouverte);
the feeds under the Licence Mobilités, the derived feeds and the feeds outside the manifest are
left out (DATA-LICENCES.md). OUT_DIR receives:

- gtfs-france-feeds-DATE.tar.gz: gtfs-france-DATE/feeds/<feed>/*, with manifest.csv,
  DATA-LICENCES.md, population.csv and the base of Cerema it comes from (ODbL);
- manifest.csv and DATA-LICENCES.md, also outside the archive, as the attribution notice;
- SHA256SUMS.
"""
import argparse
import csv
import hashlib
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SNAP = os.path.join(ROOT, "snapshot")


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("feeds")
    ap.add_argument("out")
    ap.add_argument("--date", default="2026-11-28")
    ap.add_argument("--base", default=os.path.join(ROOT, "data", "manual", "base-rt-2026.ods"))
    a = ap.parse_args()

    rows = list(csv.DictReader(open(os.path.join(SNAP, "manifest.csv"), encoding="utf-8")))
    keep = [r["feed"] for r in rows if r["redistribute"] == "yes"]
    missing = [f for f in keep if not os.path.isdir(os.path.join(a.feeds, f))]
    if missing:
        sys.exit("feeds missing from %s: %s" % (a.feeds, ", ".join(missing)))

    top = "gtfs-france-%s" % a.date
    stage = os.path.join(a.out, "stage", top)
    os.makedirs(os.path.join(stage, "feeds"), exist_ok=True)
    for f in keep:                      # symbolic links: tar follows them (-h), nothing is copied
        link = os.path.join(stage, "feeds", f)
        if not os.path.lexists(link):
            os.symlink(os.path.abspath(os.path.join(a.feeds, f)), link)
    extra = [os.path.join(SNAP, "manifest.csv"), os.path.join(ROOT, "DATA-LICENCES.md"),
             os.path.join(SNAP, "population.csv")]
    if os.path.exists(a.base):
        extra.append(a.base)
    for p in extra:
        shutil.copy2(p, stage)

    tgz = os.path.join(a.out, "gtfs-france-feeds-%s.tar.gz" % a.date)
    with open(tgz, "wb") as out:
        tar = subprocess.Popen(["tar", "-ch", "--sort=name", "--owner=0", "--group=0", "--numeric-owner",
                                "-C", os.path.dirname(stage), top], stdout=subprocess.PIPE)
        gz = subprocess.Popen(["pigz", "-9", "-n"], stdin=tar.stdout, stdout=out)
        tar.stdout.close()
        if gz.wait() or tar.wait():
            sys.exit("tar or pigz failed")
    shutil.rmtree(os.path.join(a.out, "stage"))
    for p in extra[:2]:
        shutil.copy2(p, a.out)

    names = sorted(n for n in os.listdir(a.out) if n != "SHA256SUMS")
    with open(os.path.join(a.out, "SHA256SUMS"), "w") as f:
        for n in names:
            f.write("%s  %s\n" % (sha256(os.path.join(a.out, n)), n))
    print("%d feeds; %s, %.2f GB" % (len(keep), tgz, os.path.getsize(tgz) / 1e9))


if __name__ == "__main__":
    main()
