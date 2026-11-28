#!/bin/sh
# GTFS France: run the engines on workloads and scales, one engine at a time (one harness
# process per engine, so that a patched engine gets the environment of its patches only).
#
#   scripts/gtfs_france_runs.sh "<workloads>" "<scales>" ["<engines>"]
#
#   scripts/gtfs_france_runs.sh "gtfs-france-cities gtfs-france-cities-feeds" "1 2"
#
# Engines: the RML engines with the patches proposed upstream (scripts/patches/, built by
# scripts/patches/build.sh into engines/), and SPARQL-Generate on the mappings translated
# by rml2sparql-generate only (sg-java-translated, pysparql-generate-translated).
# Environment (with defaults):
#   KGC_BENCH_RESULTS   results/gtfs-france-<date>   the results directory
#   KGC_BENCH_SLICE     agents-kgcw.slice            the systemd slice of the runs
#   KGC_BENCH_PYSG_PYTHON ~/.venvs/pysg/bin/python   the Python of pysparql-generate
#   RUNS (1) TIMEOUT (600) MEM_CAP (12G)             harness.perf options
#   EXTRA                                             more harness.perf options
set -e
workloads=$1; scales=$2
engines=${3:-"morph-kgc flexrml sdm-rdfizer burp rmlmapper sg-java-translated pysparql-generate-translated"}
cd "$(dirname "$0")/.."
: "${KGC_BENCH_RESULTS:=$PWD/results/gtfs-france-$(date +%F)}"
: "${KGC_BENCH_SLICE:=agents-kgcw.slice}"
: "${KGC_BENCH_PYSG_PYTHON:=$HOME/.venvs/pysg/bin/python}"
: "${JAVA_HOME:=/usr/lib/jvm/java-21-openjdk-amd64}"
export KGC_BENCH_RESULTS KGC_BENCH_SLICE KGC_BENCH_PYSG_PYTHON JAVA_HOME
PY=${PY:-$HOME/.venvs/kgc-bench/bin/python}
patches() { # the subjects of the patches of an engine, comma-separated (as build.sh)
  for p in scripts/patches/$1/*.patch; do sed -n 's/^Subject: \[PATCH[^]]*\] //p' "$p" | head -1; done | paste -sd, -
}
for e in $engines; do
  unset KGC_BENCH_PATCHES KGC_BENCH_PYTHONPATH_MORPH_KGC KGC_BENCH_PYTHONPATH_SDM_RDFIZER \
    KGC_BENCH_PIN_FLEXRML_VERSION KGC_BENCH_PIN_BURP_VERSION KGC_BENCH_PIN_RMLMAPPER_VERSION
  . ./versions.env
  case $e in
  morph-kgc) export KGC_BENCH_PYTHONPATH_MORPH_KGC=$PWD/engines/morph-kgc-patched
             export KGC_BENCH_PATCHES="main 979ade7, $(patches morph-kgc)" ;;
  sdm-rdfizer) export KGC_BENCH_PYTHONPATH_SDM_RDFIZER=$PWD/engines/sdm-rdfizer-patched
             export KGC_BENCH_PATCHES="$(patches sdm-rdfizer)" ;;
  flexrml)   export KGC_BENCH_PIN_FLEXRML_VERSION=$FLEXRML_VERSION+patched
             export KGC_BENCH_PATCHES="$(patches flexrml)" ;;
  burp)      export KGC_BENCH_PIN_BURP_VERSION=$BURP_VERSION+patched
             export KGC_BENCH_PATCHES="$(patches burp)" ;;
  rmlmapper) export KGC_BENCH_PIN_RMLMAPPER_VERSION=development-86e961d7+patched
             export KGC_BENCH_PATCHES="$(patches rmlmapper)" ;;
  esac
  echo "== $e ($(date +%T))"
  # shellcheck disable=SC2086
  $PY -m harness.perf --workloads $workloads --scales $scales --engines "$e" \
    --runs "${RUNS:-1}" --timeout "${TIMEOUT:-600}" --mem-cap "${MEM_CAP:-12G}" $EXTRA \
    2>&1 | grep -E "^==|^  [a-z]|check" || true
done
