#!/bin/sh
# GTFS France: the engines on workloads and scales, one engine at a time, each with the patches
# proposed upstream when they are built: scripts/patched_runs.sh of kgc-bench, run from its
# checkout (KGC_BENCH_ROOT), with the results of this repository.
#
#   scripts/runs.sh "<workloads>" "<scales>" ["<engines>"]
#   scripts/runs.sh "gtfs-france-cities gtfs-france-cities-feeds" "1 2"
#
# Environment (with defaults):
#   KGC_BENCH_ROOT      ../kgc-bench                   the checkout of kgc-bench (engines/, third_party/)
#   KGC_BENCH_RESULTS   results/gtfs-france-<date>     the results directory
#   GTFS_FRANCE_DATA    data/                          the data of GTFS France (gtfs_france.snapshot)
#   SPARQL_GENERATE_TEMP_DIR, SPARQL_GENERATE_MAX_TEMP_SIZE  the temporary files of pysparql-generate
#   and those of patched_runs.sh (KGC_BENCH_SLICE, RUNS, TIMEOUT, MEM_CAP, EXTRA, PY).
set -e
here=$(cd "$(dirname "$0")/.." && pwd)
: "${KGC_BENCH_ROOT:=$here/../kgc-bench}"
: "${KGC_BENCH_RESULTS:=$here/results/gtfs-france-$(date +%F)}"
: "${GTFS_FRANCE_DATA:=$here/data}"
: "${SPARQL_GENERATE_TEMP_DIR:=$KGC_BENCH_RESULTS/tmp/pysg}"
: "${SPARQL_GENERATE_MAX_TEMP_SIZE:=20GB}"
mkdir -p "$SPARQL_GENERATE_TEMP_DIR"
export KGC_BENCH_ROOT KGC_BENCH_RESULTS GTFS_FRANCE_DATA SPARQL_GENERATE_TEMP_DIR SPARQL_GENERATE_MAX_TEMP_SIZE
# the workloads of GTFS France, also when this repository is not installed
export PYTHONPATH="$here${PYTHONPATH:+:$PYTHONPATH}"
export KGC_BENCH_WORKLOADS="${KGC_BENCH_WORKLOADS:-gtfs_france.workloads}"
exec "$KGC_BENCH_ROOT/scripts/patched_runs.sh" "$@"
