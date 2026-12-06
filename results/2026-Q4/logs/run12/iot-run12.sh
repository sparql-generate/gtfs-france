#!/bin/bash
# run12 (after run11): C3 issues of GTFS France again, same campaign. c3-issues.rqg put a
# member name in $['...'], invalid for network names with an apostrophe ("May'bus"): their
# dates were lost by both SPARQL-Generate implementations (kgc-bench-france 44245e0). The
# fixed query is copied into this clone; the C3 rows of run11 are moved to perf.csv.run12-removed.
set -u
export XDG_RUNTIME_DIR=/run/user/$(id -u) DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/$(id -u)/bus
unset DISPLAY WAYLAND_DISPLAY
B=~/kgc-bench-france; cd $B
ID=2026-11-30-gtfs-france
export KGC_BENCH_CAMPAIGN=$ID
export KGC_BENCH_MEM_CAP=24G KGC_BENCH_MEM_TOTAL=26G MEM_CAP=24G KGC_BENCH_CPUS=2-11
export KGC_BENCH_SLICE=agents-kgcbench.slice
export KGC_BENCH_PUBLIC_LOG=/var/www/html/mqtt/benchmark.log KGC_BENCH_WORK=$HOME/work
export KGC_BENCH_PYSG_PYTHON=$HOME/.venvs/pysg/bin/python JAVA_HOME=/usr/lib/jvm/java-21-openjdk-amd64
export KGC_BENCH_RESULTS=$B/results/iot-gtfs-france-2026-11-30
export RUNS=3 TIMEOUT=600
. ~/.venvs/kgc-bench/bin/activate
PY=$HOME/.venvs/kgc-bench/bin/python; export PY
plog() { echo "$(date -Iseconds) campaign=$ID event=$*" >> $KGC_BENCH_PUBLIC_LOG; }
L=$HOME/run12-prep.log
plog "run start run12-prep"
cp workloads/gtfs-france-existence/c3-issues.rqg workloads/gtfs-france-existence/c3-issues.rqg.run11 2>/dev/null
cp $HOME/run12/c3-issues.rqg workloads/gtfs-france-existence/c3-issues.rqg
sha256sum workloads/gtfs-france-existence/c3-issues.rqg >> $L
$PY - <<'PY' >> $L 2>&1
import csv, os, shutil
d = os.environ["KGC_BENCH_RESULTS"]
for f in ("perf.csv", "perf-runs.csv"):
    p = os.path.join(d, f)
    shutil.copy(p, p + ".run12-backup")
    r = csv.DictReader(open(p, newline="")); fields = r.fieldnames; rows = list(r)
    drop = lambda x: x["workload"].startswith("gtfs-france-") and x["workload"].endswith("-issues")
    w = csv.DictWriter(open(p, "w", newline=""), fieldnames=fields); w.writeheader()
    w.writerows([x for x in rows if not drop(x)])
    w = csv.DictWriter(open(p + ".run12-removed", "w", newline=""), fieldnames=fields); w.writeheader()
    w.writerows([x for x in rows if drop(x)])
    print(f, len(rows), "->", sum(1 for x in rows if not drop(x)))
PY
plog "run end run12-prep"
R() { local n=$1; shift; plog "run start $n"; sh scripts/gtfs_france_runs.sh "$@" >> $HOME/run12-$n.log 2>&1; plog "run end $n exit=$?"; }
R R0-cities "gtfs-france-cities-issues" "1 2 3 4 5 6 7 8 9 10" "sg-java pysparql-generate sparql-anything"
R R0-k "gtfs-france-k-issues" "10 50 100" "sg-java pysparql-generate sparql-anything"
plog run12-done
