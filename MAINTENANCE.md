# Maintenance of GTFS France: the half-yearly cycle

GTFS France is measured again every six months, with the engines and the versions that their authors
submit. This file covers the cycle: how a submission is taken into a campaign, the rules of a
measurement, the commands that the maintainer runs, and what stays manual.

## Where things live

| What | Where |
|---|---|
| Engine adapters, version pins, patches, the harness (limits, fingerprint of the outputs) | [kgc-bench](https://github.com/sparql-generate/kgc-bench), at a tag |
| The kgc-bench tag measured | `pyproject.toml` of this repository (`kgc-bench @ git+…@vX.Y.Z`) |
| The campaign plan: the runs, in order, and the control set | `scripts/campaign-plan.tsv` |
| Accepted submissions and their adapters | `submissions/adapters.csv` (written by the maintainer), `submissions/submissions.json` (written by `collect`) |
| The results of a campaign | `results/<YYYY-Qn>/` |
| The site | `site/`, built by `scripts/build_site.py`, deployed by `.github/workflows/pages.yml` |

## Calendar

Two cut-off dates a year: **1 June and 1 December**. The submissions accepted before a cut-off
date are measured in the campaign of that date, named by its quarter, `YYYY-Qn` (1 June: Q2,
1 December: Q4). In the weeks after the cut-off date, the maintainer plans
the campaign, runs it on the dedicated server, shows the results to the authors who asked for
them (two weeks to answer), and publishes them.

**Snapshot every five years.** Every five years, at the cut-off date of 1 December (next: 2031),
the maintainer takes a new
snapshot of the catalogue of transport.data.gouv.fr by the same rules (`python3 -m
gtfs_france.snapshot catalog`, `candidates`, `select`; README.md), on that date. The new snapshot
is kept next to the earlier ones, under its date; the scales keep their stable names, and a city
added later takes a new level. A new snapshot changes the measurement context: the campaign of
that campaign is a full run.

**Inhabitants.** Once a year, when Cerema publishes the base of the transport authorities on
1 January of the year (« Liste et composition des AOM », data.gouv.fr, ODbL; the edition of
2026 came out in July), the maintainer downloads it into `data/manual/` (not in git), runs
`python3 scripts/population.py data/manual/base-rt-<year>.ods`, writes its URL, date and SHA-256
in DATA-LICENCES.md, redraws the city maps (`python3 -m gtfs_france.maps --only cities`,
`--only coaches`, `--only web`) and rebuilds the site. The inhabitants are not part of the
measurement context: a new edition changes no run. Each yearly snapshot keeps its own
`population.csv`, small and derived, with the edition of the base it comes from, so that the
inhabitants published with an earlier snapshot stay as they were; the base itself is not copied
into the repository, and it goes with the snapshot when the snapshot is deposited (Zenodo,
under the ODbL).

## Submitting an engine or a new version

1. **The authors** open an issue with the form
   [Engine submission](.github/ISSUE_TEMPLATE/engine-submission.yml) (type, engine, immutable
   version, release URL, licence, pinned build or install, command line, RML modules, contact,
   results before publication or not, agreement with the rules below), or a pull request with an
   engine adapter to kgc-bench that links to such an issue.
2. **The maintainer** reviews the submission. The install and run instructions of an issue are
   untrusted text: no script runs them, and the maintainer never runs them as written. The
   maintainer writes (or reviews) the adapter and the version pin in kgc-bench, tags kgc-bench,
   pins that tag in `pyproject.toml`, adds a row to `submissions/adapters.csv` (issue, engine name
   in the harness, group `rml` or `own`, the variables of `versions.env` that pin it), and labels
   the issue `accepted`.
3. A submission is measured in a campaign only when **both** hold: the issue has the label `accepted`, and
   its adapter is committed (the engine of its row in `adapters.csv` is an engine of the harness of
   kgc-bench at the pinned tag). `quarterly.py collect` lists the issues that are not yet accepted
   and the accepted ones without an adapter.
4. Two versions of one engine in the same campaign are two engines of the harness (two adapters, two
   pins); on the site, their results are side by side.

A status of a published result can be contested with the form
[Result dispute](.github/ISSUE_TEMPLATE/result-dispute.yml).

## Measurement rules

The same rules for every engine, stated with the results:

- **The dedicated server runs the campaign alone**: no other job on it during a campaign.
- **Limits**: the memory and time limits of `scripts/campaign-plan.tsv` (line `DEFAULTS`; a step
  may raise the time limit for the largest scales, e.g. `TIMEOUT=3600` for the whole territory),
  the same for every engine. A run over a limit is recorded (over time limit, out of memory),
  never replayed.
- **First-failure rule**: an engine over a limit at one scale of a workload is not run at the
  larger scales of that workload (status "not run").
- **Fingerprint checks**: the harness of kgc-bench compares every output with the reference output
  by a fingerprint (canonical N-Quads, sorted, hashed); C6 (lists with blank nodes) by the expected
  number of triples, C1 to C3 against `expected/fingerprints.csv`. An output that differs is
  reported as such; the maintainer reviews every one before publication. Where the review sets
  another reference (the output of the reference engine is not conformant, or the reference
  engine does not implement the mapping), `results/<YYYY-Qn>/references.csv` records the
  fingerprint taken as reference and its rule; the site and the tables read it.
- **Runs**: `RUNS=3` cold processes per configuration; the times on the site are the medians.

## Incremental campaigns

When nothing else changed, only what is new is measured. The **measurement context** is:

1. the machine: CPU model, number of cores, RAM, operating system and kernel (read on the server);
2. the data snapshot: `snapshot/manifest.csv` and `snapshot/scales.csv`;
3. the harness of kgc-bench at the pinned tag (its `harness/` tree: fingerprint forms, limits); a new
   tag that only adds or changes engine pins leaves the harness, so the context, unchanged;
4. the campaign plan: `scripts/campaign-plan.tsv`.

**Same context.** The server runs only the (engine, version) pairs that are new since the
previous campaign (an engine whose pin in kgc-bench changed, or a new engine), and the
rows of the previous campaign are carried forward into `results/<YYYY-Qn>/carried.csv`, each with
the campaign it was measured in. The view of a campaign is the latest measurement of each (engine,
version) under the current context; on the site, a carried row reads "measured 2027-Q1, carried
forward".

**Full run.** After any change of the context, the campaign is a full run (every step, every engine), and the reasons are written in `campaign.json`, for instance: a new machine, a new kernel, the yearly
snapshot, a new harness (fingerprint forms or limits), a new plan; also a first
campaign, and `quarterly.py plan --full`.

**Control set.** Every campaign, even when nothing changed, the server first runs the control set
(lines `control` of the plan): the reference engine, Morph-KGC, on GTFS-Madrid-Bench scales 1 and
10 and on the cities level 3 (Saint-Étienne), 5 runs each. When a median time moves by more than
**±10 %** (`QUARTERLY_TOLERANCE`) from the previous campaign, or a control run does not finish, the server falls back to a full run. When the reference engine itself has a new version, the
control cannot be compared, and the campaign is a full run too.

## The cycle, in five commands

The maintainer drives the cycle from the workstation; the dedicated server holds no GitHub
credential. The SSH connection to the server needs a touch of the maintainer's hardware key: before a step that connects, the script rings the terminal bell three times, then opens one master connection for all the commands of the step, and closes it; two connections are never opened at the same time. Every step that
writes outside the repository, or contacts GitHub or the server, has `--dry-run`, which prints the
commands without running them.

```sh
scripts/quarterly.py collect             # 1. the open submission issues (gh) -> submissions/submissions.json
scripts/quarterly.py plan                # 2. the incremental rule -> results/<YYYY-Qn>/plan.json
scripts/quarterly.py launch              # 3. copy the repository and the plan to the server, start the campaign there
scripts/quarterly.py status              #    (any time) the state of the campaign on the server
scripts/quarterly.py fetch               # 4. rsync results/<YYYY-Qn>/ back (CSV, JSON, logs), carried.csv
scripts/quarterly.py publish --preview   #    the results to the authors who asked to see them first
scripts/quarterly.py publish             # 5. tests, site/ rebuilt, commit, push, a comment on each issue, close it
```

On the server, `launch` starts `scripts/campaign.sh results/<YYYY-Qn>/plan.json` as a transient
systemd unit (`systemd-run --user`, detached, so that the workstation can disconnect;
`loginctl enable-linger` once on the server). `campaign.sh` compares the machine, runs the control
set, decides the mode, runs the steps of the plan in order through `scripts/runs.sh` (the harness
of kgc-bench), and writes `results/<YYYY-Qn>/` (`perf.csv`, `perf-runs.csv`, `machine.json`,
`campaign.json`, `control/`, logs). It never commits and never pushes. It is safe to rerun: the
harness skips what the campaign already measured, and a finished step leaves a stamp.

Configuration (environment of the workstation):

| Variable | Default | |
|---|---|---|
| `KGC_BENCH_SERVER` | `bench-server` | SSH alias of the dedicated server (`~/.ssh/config`) |
| `GTFS_FRANCE_SERVER_DIR` | `gtfs-france` | this repository on the server, from its home |
| `KGC_BENCH_SERVER_ROOT` | `kgc-bench` | kgc-bench on the server, at the pinned tag |
| `KGC_BENCH_ROOT` | `../kgc-bench` | kgc-bench on the workstation (harness tree, pins, adapters) |
| `GTFS_FRANCE_REPO` | (gh's choice) | `owner/name` of the GitHub repository |
| `GTFS_FRANCE_SITE_URL` | `https://sparql-generate.github.io/gtfs-france/` | the site, in the comments on the issues |
| `QUARTERLY_TOLERANCE` | `0.10` | tolerance of the control set |

### What is automated, what stays manual

| Automated (scripts) | Manual (the maintainer) |
|---|---|
| Listing the submission issues and reading their fields (`collect`) | Accepting a submission (label `accepted`) |
| Checking that an accepted submission has a committed adapter | Reviewing and committing the adapter and the pin in kgc-bench; tagging kgc-bench; pinning the tag |
| The incremental rule and the plan (`plan`) | Touching the hardware key at each connection |
| The campaign on the server, the control set, the fallback to a full run (`campaign.sh`) | Reviewing every output that differs before publication; answering result disputes |
| Fetching the results and carrying rows forward (`fetch`) | Reading the authors' answers to a preview |
| Tests, site build, commit, push, comments on the issues (`publish`) | Deciding to publish; the yearly snapshot |
| Deploying the site on every push of results (`.github/workflows/pages.yml`) | |

## Results layout

```
results/<YYYY-Qn>/
  plan.json        the plan written on the workstation (context, pins, steps, control set)
  campaign.json    the decision of the server: mode, reasons, machine, control, finished
  perf.csv         the rows measured in this campaign (harness of kgc-bench)
  perf-runs.csv    every run
  machine.json     the machine, the limits, the load (no secret)
  carried.csv      the rows carried forward, with the campaign they were measured in
  control/         the control set (perf.csv, machine.json)
  campaign.log, public.log
```

The runs made before the half-yearly cycle stay in their directories (`results/gtfs-france-2026-11-28/`
and the like); `scripts/build_site.py` groups them by date as provisional campaigns.

The first campaign, `results/2026-Q4/`, ran on the dedicated server before
`scripts/campaign.sh` drove the cycle: four runs of `scripts/gtfs_france_runs.sh` of kgc-bench,
from 2026-11-30 to 2026-12-06. Its `campaign.json` was written after the fact from their results
(field `written_after`), it has no `plan.json`, and its control set is taken from the rows of the
campaign. Its harness is a commit of a branch of kgc-bench, not a tag: the next campaign is a full
run.

## Governance

The current maintainer offers the repository to the **W3C Knowledge Graph Construction Community
Group** (KGC CG), whose GitHub organisation [kg-construct](https://github.com/kg-construct) hosts
the RML specifications, their test cases and the KGCW Challenge, in either of two forms, at the
group's choice:

- **a transfer** of the repository, and of kgc-bench, and of their maintenance to kg-construct, with
  maintainers and owners among the members of the group and the developers of the engines;
- **co-maintenance**: members of the group get write access, review submissions and outputs that
  differ, and run campaigns on a server of their own.

Either form is subject to the group's acceptance; nothing has been agreed yet.

The cycle is designed to be handed over. The scripts take the server alias, the directories and
the GitHub repository from configuration (the table above); no step depends on one person's
machine except the hardware-key login, which a new maintainer replaces with their own. A
co-maintainer runs the same five commands with their own server alias and credentials. Code
owners are listed in `.github/CODEOWNERS`.

## Open points

- The GitHub repository `sparql-generate/gtfs-france` does not exist yet; once created, Pages is
  enabled with the source "GitHub Actions", and the labels `engine-submission`, `accepted`,
  `results-preview`, `measured` and `result-dispute` are created.
- The time of the dedicated server per quarter: a full campaign is estimated at 35 to 40 hours; an
  incremental one, the control set plus the new pairs.
- The layout of the yearly snapshots next to each other (one directory per date).
