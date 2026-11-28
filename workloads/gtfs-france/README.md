# GTFS France

A knowledge graph construction workload built from real GTFS feeds of the French National
Access Point for transport data, [transport.data.gouv.fr](https://transport.data.gouv.fr),
laid out as [GTFS-Madrid-Bench](https://github.com/oeg-upm/gtfs-bench) (its ten tables, their
columns, its official RML mapping) so that the two can be compared.

| | GTFS-Madrid-Bench | GTFS France |
|---|---|---|
| Data | one feed (Madrid metro), scaled by VIG 1.8: every table multiplied by N | N real feeds, as published |
| Scale | the factor N (1, 5, 10, 50, 100, 500, 1000) | the number of feeds N, the first N of the manifest: 3 (the rail core), 13, 53, 103 |
| Identifiers | unique in the data set | unique in their feed only: every IRI carries the feed |
| Shapes | in every copy (most of the triples) | only in the regional and urban feeds; none in the rail core |
| Heterogeneity | none (copies) | absent optional files and columns, row orders, sizes from 6 to 159,379 trips |

**Status: provisional.** The selection rule of the regional feeds (below) is not settled; the
manifest is that of the default rule.

## Contents of this directory

| File | Content |
|---|---|
| `manifest.csv` | the snapshot: one row per feed (feed name, group and rank, dataset and resource ids, title, producer, licence and its SPDX id, page, original URL, **permanent URL of the archived copy**, date of the copy, size, **SHA-256 of the archive**, trips, shapes) |
| `stats.csv` | rows and bytes of every normalised table of every feed |
| `README.md` | this file |

The data are **not** in git (`data/` is ignored). `scripts/gtfs_france.py` rebuilds them under
`data/gtfs-france/`.

## Rebuilding the snapshot

```sh
python3 -I scripts/gtfs_france.py fetch      # archives of the manifest, SHA-256 checked
python3 -I scripts/gtfs_france.py build      # normalised feeds and scales 3, 13, 53, 103
python3 -I scripts/gtfs_france.py stats      # stats.csv
```

`fetch` downloads every archive from its **permanent URL**: the copy archived by
transport.data.gouv.fr on the date recorded (`archived_at`), not the producer's current file,
which changes every few days. A checksum that differs from the manifest stops the script. The
download limit is 2 GB (`--max-bytes`).

The manifest itself was made by two more steps, which depend on the date:

```sh
python3 -I scripts/gtfs_france.py catalog --date 2026-11-28   # /api/datasets and one record per dataset
python3 -I scripts/gtfs_france.py candidates                  # catalog/candidates.csv, with the exclusions
python3 -I scripts/gtfs_france.py select --rule hash --k 100  # manifest.csv
```

### The feeds

- **The rail core** (scale 3): Réseau SNCF TGV, Intercités et TER (SNCF, ODbL), SNCF Transilien
  (SNCF, ODbL), Réseau national Trenitalia France (Trenitalia France, Licence Ouverte 2.0).
  None has shapes.
- **Regional and urban feeds** (scales 13, 53, 103: 10, 50, 100 of them). The candidates are the
  GTFS resources of the catalogue of 2026-11-28 (566 resources of 493 datasets), minus, in this
  order: the datasets that are not public transit; the regional aggregates
  (« Agrégat des réseaux urbains et interurbains de … », which duplicate the urban networks);
  licences other than ODbL and Licence Ouverte (`notspecified`, the Licence Mobilités);
  unavailable resources; resources without an archived copy; feeds without shapes; feeds with
  a rail mode (which duplicate the rail core); feeds whose validity ended before the date;
  feeds without trips; and, in a dataset with several GTFS resources, all but the one with the
  most trips. 364 candidates remain. **Rule `hash`** (default): the candidates in the order
  of SHA-256(`gtfs-france-2026-11-28:<resource id>`), the first K; the scales are nested
  (the 10 feeds of scale 13 are in scale 53). Rules `largest` and `smallest` order them by
  trips.

### Normalisation (untimed, part of the data set)

Every feed is written in the layout of GTFS-Madrid-Bench (`data/gtfs-france/feeds/<feed>/`):

- the ten tables `AGENCY.csv` … `TRIPS.csv`, with the columns of GTFS-Madrid-Bench in its
  order; a column that the feed does not have is empty, a column that GTFS-Madrid-Bench does
  not have is dropped, a file that the feed does not have is written with its header only
  (`NOTES.txt` lists them); UTF-8 without BOM (CP-1252 when a file is not UTF-8, noted), LF,
  RFC 4180 quoting, blank lines dropped, values trimmed;
- dates `YYYYMMDD` written `YYYY-MM-DD`, the lexical form of `xsd:date` that the mapping gives
  them; `exception_type` 1 (service added) written 1 and 2 (service removed) written 0, the
  `xsd:boolean` of the mapping; the `agency_id` of a route filled in when the feed has exactly
  one agency (GTFS allows it to be omitted then); times (`25:10:00`) and the order of the rows
  kept as published.

Every scale N (`data/gtfs-france/<N>/`) has two layouts of the same rows:

- `TABLE-<feed>.csv` for every feed (symbolic links), listed in `FEEDS.csv`: the input of the
  workload `gtfs-france-feeds`, whose RML mapping is the official one once per feed (13 N
  triples maps);
- `concat/TABLE.csv`: the tables of all feeds concatenated, a first column `feed_id`: the input
  of the workload `gtfs-france`, whose mapping is the official one with `{feed_id}` in every IRI
  that is local to a feed and a second join condition on `feed_id` in each of its twelve joins
  (13 triples maps).

The two give the same triples; the harness checks it by fingerprint.

## Licences and redistribution

The feeds keep their licences; the `licence` and `licence_spdx` columns of the manifest give
the licence of each one, and `publisher` and `page_url` its producer and its page.

- **ODbL 1.0** (Open Database License, `ODbL-1.0`): use, copy, distribution and adaptation are
  allowed with **attribution** (the producer and the licence, with a link to it, in any notice
  of the database or of a work produced from it) and **share-alike**: a database derived from
  an ODbL database (here: the normalised tables, the concatenated tables, and the RDF graphs
  that the mappings produce from them) is, when it is distributed or used publicly, offered
  under the ODbL; a technical restriction (DRM) requires a parallel unrestricted copy. The
  results of a measurement (times, memory, counts) are a *Produced Work*: they need the
  attribution notice only.
- **Licence Ouverte 2.0 / Etalab Open Licence 2.0** (`etalab-2.0`; 1.0 for `etalab-1.0`):
  reuse of every kind, with **attribution**: the producer and the date of the last update of the
  data (the column `archived_at`). The Licence Ouverte 2.0 is stated compatible with the ODbL:
  data under it may be combined into a database distributed under the ODbL.

**Redistributing the snapshot** (for instance on Zenodo, to archive the data of a campaign):

- the archives as downloaded, or the normalised data, may be deposited **under ODbL 1.0**
  (Zenodo offers `odbl-1.0`) as one database, with `manifest.csv` as the attribution notice
  (producer, licence, page and date of every feed) and this section;
- a deposit of the Licence Ouverte feeds alone may keep the Licence Ouverte 2.0, with their
  attribution;
- the RDF outputs of the mappings, if they are deposited, are derived databases of the ODbL
  feeds: the same licence and notice;
- the mappings, scripts and harness are those of kgc-bench (Apache-2.0); the measurements are
  Produced Works (attribution notice).

This section records our reading of the two licences, to be checked by the depositor; the
licence texts are at <https://opendatacommons.org/licenses/odbl/1-0/> and
<https://www.etalab.gouv.fr/licence-ouverte-open-licence/>.

## Design notes

- Real and heterogeneous data in place of N synthetic copies: the number of feeds, the
  distribution of their sizes and their variations of the schema are those of a national
  catalogue. The volume of a scale is not proportional to N.
- Shapes exist only in the regional and urban feeds: the challenges that rest on `SHAPES`
  (an ordered geometry, an RDF list of the points, the join of `SHAPES` with itself) are
  measured on scales above 3.
- The identifiers of GTFS are unique in their feed only, so every IRI carries the feed; with
  one set of files per feed, a mapping language whose sources are constants needs one copy of
  the mapping per feed (`gtfs-france-feeds`).
