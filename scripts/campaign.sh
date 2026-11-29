#!/bin/sh
# The quarterly campaign of GTFS France, on the dedicated server: runs a plan written by
# `scripts/quarterly.py plan` on the workstation, with the harness of kgc-bench, and writes the
# results next to the plan. It never commits and never pushes: the maintainer fetches the
# results from the workstation (`scripts/quarterly.py fetch`).
#
#   scripts/campaign.sh results/<YYYY-Qn>/plan.json
#
# Started detached by `scripts/quarterly.py launch`, as a transient systemd unit, so that the
# workstation can disconnect:
#
#   cd ~/gtfs-france && systemd-run --user --unit=gtfs-france-2027-q1 --collect --same-dir --property=KillMode=control-group \
#     --setenv=KGC_BENCH_ROOT=$HOME/kgc-bench /bin/sh scripts/campaign.sh results/2027-Q1/plan.json
#
# (`loginctl enable-linger` once for the user, so that the unit outlives the SSH session.)
#
# Steps:
#   1. the machine: compared with the machine of the previous campaign (quarterly.py decide);
#   2. the control set (kind "control" of the plan), every quarter, in results/<campaign>/control/;
#      its median times against those of the previous campaign (quarterly.py decide --control):
#      a drift beyond the tolerance, or a new machine, makes the campaign a full run;
#   3. the steps of the plan, in its order, through scripts/runs.sh: only the new (engine,
#      version) pairs when the context is unchanged, every step otherwise;
#   4. campaign.json marked finished.
#
# Safe to rerun: the harness skips what the campaign already measured (KGC_BENCH_CAMPAIGN), a
# finished step leaves a stamp results/<campaign>/.done-<step>, and the decisions of steps 1
# and 2 are kept in campaign.json.
#
# Environment: KGC_BENCH_ROOT (default ../kgc-bench), GTFS_FRANCE_DATA, and those of
# scripts/runs.sh. The outputs of the engines go to work/<campaign>/ (KGC_BENCH_WORK), outside
# results/, and are deleted by the harness once fingerprinted.
set -eu
plan=${1:?usage: scripts/campaign.sh results/<YYYY-Qn>/plan.json}
here=$(cd "$(dirname "$0")/.." && pwd)
cd "$here"
dir=$(dirname "$plan")
campaign=$(basename "$dir")
PY=${PY_QUARTERLY:-python3}
RUNS_SH=${RUNS_SH:-scripts/runs.sh}     # tests put a stub here
: "${KGC_BENCH_ROOT:=$here/../kgc-bench}"
: "${KGC_BENCH_WORK:=$here/work/$campaign}"
export KGC_BENCH_ROOT KGC_BENCH_WORK
export KGC_BENCH_CAMPAIGN="$campaign"
export KGC_BENCH_PUBLIC_LOG="$here/$dir/public.log"
mkdir -p "$KGC_BENCH_WORK" "$dir/control"
log() { echo "$(date +%FT%T) $*" | tee -a "$dir/campaign.log"; }

run_steps() { # $1: run | control, $2: the results directory
  "$PY" -I scripts/quarterly.py steps --kind "$1" "$plan" > "$dir/.steps-$1"
  while IFS='	' read -r id workloads scales engines extra; do
    [ -e "$dir/.done-$id" ] && { log "$id: done earlier"; continue; }
    log "$id: $workloads | $scales | $engines | $extra"
    [ "$extra" = "-" ] && extra=""
    # shellcheck disable=SC2086
    env $extra KGC_BENCH_RESULTS="$2" sh "$RUNS_SH" "$workloads" "$scales" "$engines" < /dev/null
    touch "$dir/.done-$id"
  done < "$dir/.steps-$1"
}

log "campaign $campaign: start"
[ -e "$dir/.done-machine" ] || { "$PY" -I scripts/quarterly.py decide "$plan" | tee -a "$dir/campaign.log"; touch "$dir/.done-machine"; }
run_steps control "$here/$dir/control"
[ -e "$dir/.done-control" ] || { "$PY" -I scripts/quarterly.py decide --control "$plan" | tee -a "$dir/campaign.log"; touch "$dir/.done-control"; }
run_steps run "$here/$dir"
"$PY" -I scripts/quarterly.py finish "$plan"
log "campaign $campaign: finished"
