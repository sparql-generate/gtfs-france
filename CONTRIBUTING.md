# Contributing to GTFS France

Thank you for your interest in GTFS France.

- **To have an engine measured**, or a new version of an engine: open an issue with the
  [engine submission form](.github/ISSUE_TEMPLATE/engine-submission.yml) (on GitHub: *New issue*,
  *Engine submission*). The engine adapters live in
  [kgc-bench](https://github.com/sparql-generate/kgc-bench); a pull request there with the adapter
  of your engine, linked to the issue, is welcome. The cycle, the cut-off dates and the
  measurement rules are in [MAINTENANCE.md](MAINTENANCE.md).
- **To contest a published result** (an output reported as different, an error, a time-out):
  open an issue with the [result dispute form](.github/ISSUE_TEMPLATE/result-dispute.yml).
- **For the data** (a feed, the snapshot, the licences), see [README.md](README.md) and
  [DATA-LICENCES.md](DATA-LICENCES.md); questions on a feed go to its producer.
- **For the code** of this repository (the snapshot, the workloads, the site): pull requests come
  with their tests (`pytest tests`); `python3 scripts/build_site.py` rebuilds `site/`.

The commands of a submission are reviewed, never run as written. Contributions are under the
Apache License 2.0, as the code of the repository.
