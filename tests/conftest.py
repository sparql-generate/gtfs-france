"""The workloads of GTFS France registered with the harness of kgc-bench, also when the
package is not installed (its entry point then does not exist)."""
import os

os.environ.setdefault("KGC_BENCH_WORKLOADS", "gtfs_france.workloads")
