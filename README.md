# GTFS France

A knowledge graph construction workload built from real GTFS feeds of the French National
Access Point for transport data, [transport.data.gouv.fr](https://transport.data.gouv.fr),
laid out as [GTFS-Madrid-Bench](https://github.com/oeg-upm/gtfs-bench) (its ten tables, their
columns, its official RML mapping) so that the two can be compared.

| | GTFS-Madrid-Bench | GTFS France |
|---|---|---|
| Data | one feed (Madrid metro), scaled by VIG 1.8: every table multiplied by N | N real feeds, as published |
| Scale | the factor N (1, 5, 10, 50, 100, 500, 1000) | a set of real feeds, in three series (below) |
| Identifiers | unique in the data set | unique in their feed only: every IRI carries the feed |
| Shapes | in every copy (most of the triples) | only in the regional and urban feeds; none in the rail core |
| Heterogeneity | none (copies) | absent optional files and columns, row orders, sizes from 6 to 159,379 trips |

**Status:** snapshot of 2026-11-28; first quarterly campaign, `results/2026-Q4/`, measured on the
dedicated server from 2026-11-30 to 2026-12-06 (three runs per configuration, limits of 600 s and
24 GB). The earlier runs of a shared workstation stay in their directories as a provisional
campaign.

## Quick start

GTFS France runs in the harness of [kgc-bench](https://github.com/sparql-generate/kgc-bench),
a dependency pinned to a tag, not a copy: the engines, the patches proposed to their authors
and the fingerprint of the outputs are maintained there.

```sh
git clone https://github.com/sparql-generate/kgc-bench ../kgc-bench   # engines, suites, pins
(cd ../kgc-bench && git checkout v0.2.1 && scripts/fetch_engines.sh)
python3 -m venv ~/.venvs/gtfs-france && . ~/.venvs/gtfs-france/bin/activate
pip install -e ".[test]"                    # gtfs_france, and kgc-bench v0.2.1 (the harness)
export KGC_BENCH_ROOT=$PWD/../kgc-bench    # the checkout whose engines the harness runs
python3 -m gtfs_france.snapshot all        # catalogue, archives (SHA-256 checked), feeds, scales
pytest tests
# the RML engines with the patches proposed to their authors, as measured, are built into
# ../kgc-bench/engines/ by scripts/patches/build.sh of the tag patched-engines-2026-11-28
scripts/runs.sh "gtfs-france-cities" "1 2" "morph-kgc sg-java-translated"
```

The workloads of GTFS France register with the harness by the entry point
`kgc_bench.workloads` of `pyproject.toml` (`gtfs_france.workloads`); `GTFS_FRANCE_DATA` puts
the data (about 25 GB once built) on another file system.

## Contents of this repository

| Path | Content |
|---|---|
| `snapshot/manifest.csv` | the snapshot: one row per archive (feed name, dataset and resource ids, title, producer, licence and its SPDX id, page, original URL, **permanent URL of the archived copy**, date of the copy, size, **SHA-256 of the archive**, trips, shapes, networks, whether it may be redistributed, source) |
| `snapshot/scales.csv` | the feeds of every scale of every series, and the stable name of the scale |
| `snapshot/stats.csv`, `snapshot/facts.json` | rows and bytes of every normalised table; facts of the data that the challenges rest on (`gtfs_france/facts.py`) |
| `snapshot/gtfs-france.dcat.ttl` | a DCAT and VoID description of the snapshot (`gtfs_france/dcat.py`) |
| `snapshot/catalog/` | the catalogue of the Access Point on 2026-11-28, the records of its datasets, the candidates, from which the selection is recomputed |
| `gtfs_france/` | the package: `snapshot.py` (catalogue, selection, verified download, normalisation, scales), `facts.py`, `expected.py` (the expected outputs of C1 to C3), `dcat.py`, `maps.py`, `workloads.py` (the workloads, registered with kgc-bench) |
| `challenges/` | per challenge, its mappings and queries: `lists/` (RML-CC), `lv-join/`, `catalog/` (RML-LV), `existence/` (C1 to C3: SPARQL-Generate written by hand, SPARQL Anything, ShExML) |
| `results/` | the `perf.csv` of the runs of GTFS France |
| `maps/` | maps of the scales (`gtfs_france/maps.py`) |
| `scripts/runs.sh` | the engines one at a time, with their patches (`scripts/patched_runs.sh` of kgc-bench) |
| `tests/` | tests of the package, of the site and of the quarterly cycle |
| `site/` | the results site, served by GitHub Pages: built from `results/`, `snapshot/` and `maps/` by `scripts/build_site.py` (`scripts/site_model.py`, `scripts/site_figures.py`, `scripts/site_assets/` with Leaflet 1.9.4) |
| `maps/web/` | the layers of the interactive map of the site, simplified GeoJSON (`python3 -m gtfs_france.maps --only web`) |
| `results/<YYYY-Qn>/` | a quarterly campaign: `perf.csv`, `perf-runs.csv`, `machine.json`, `campaign.json`, `control/`, logs (MAINTENANCE.md); its runs of GTFS-Madrid-Bench are the reference of the Madrid fit of the main figure |
| `results/madrid-*` | GTFS-Madrid-Bench on the shared workstation of the provisional runs: the reference of the Madrid fit when no quarterly campaign measured it |
| `scripts/population.py`, `snapshot/population.csv` | the inhabitants that each feed serves, from the base of the transport authorities of Cerema (« Liste et composition des AOM au 1/1/26 », ODbL; attribution in [DATA-LICENCES.md](DATA-LICENCES.md)) |
| `MAINTENANCE.md`, `scripts/quarterly.py`, `scripts/campaign.sh`, `scripts/campaign-plan.tsv`, `submissions/` | the quarterly cycle: submissions of engines, incremental campaigns on the dedicated server, publication |

The data are **not** in git (`data/` is ignored). `python3 -m gtfs_france.snapshot` rebuilds
them under `data/`. The base mapping is that of GTFS-Madrid-Bench (Apache-2.0), read from the
copy that kgc-bench downloads at a pinned commit, not copied here.

## Rebuilding the snapshot

```sh
python3 -m gtfs_france.snapshot unpack-catalog  # the catalogue of 2026-11-28, as recorded
python3 -m gtfs_france.snapshot fetch      # archives of the manifest, SHA-256 checked
python3 -m gtfs_france.snapshot build      # normalised feeds and the scales
python3 -m gtfs_france.snapshot stats      # stats.csv
```

`fetch` downloads every archive from its **permanent URL** (column `source`: `PAN history`): the copy archived by
transport.data.gouv.fr on the date recorded (`archived_at`), not the producer's current file,
which changes every few days. A checksum that differs from the manifest stops the script. The
download limit is 2 GB (`--max-bytes`). The access keys that some producers put in their
original URLs (`apiKey=`, `key=`…), as the catalogue publishes them, are replaced by `REDACTED`
in the files of this repository (`redact_url`): the archives are fetched from their permanent
URL, and the original URL stays on the page of the dataset.

**Lyon (TCL)** is the exception (column `source`: `manual: manual/GTFS_TCL.ZIP`): its producer,
SYTRAL Mobilités, distributes it from data.grandlyon.com to identified users only (Licence
Mobilités, art. 4.1). The archive of the snapshot (« Fichier source » `GTFS_TCL.ZIP`, modified
on 2026-11-27, 27,031,777 bytes) was downloaded from an account of the platform, from
<https://data.grandlyon.com/portail/fr/jeux-de-donnees/horaires-theoriques-reseau-transports-commun-lyonnais/telechargements>.
To rebuild the snapshot, download it from your own account, put it at
`data/manual/GTFS_TCL.ZIP`, and run `fetch`, which checks its SHA-256. A newer file
has another checksum: it is another snapshot.

The manifest itself was made by two more steps, which depend on the date:

```sh
python3 -m gtfs_france.snapshot catalog --date 2026-11-28   # /api/datasets and one record per dataset
python3 -m gtfs_france.snapshot candidates                  # catalog/candidates.csv, with the exclusions
python3 -m gtfs_france.snapshot select --rule hash --k 100  # manifest.csv
```

### The series and their scales

Workloads `gtfs-france-<series>` (concatenated tables) and `gtfs-france-<series>-feeds` (one
set of files per feed); the scale is a number in its series, so that the harness orders the
scales and does not run an engine above a scale it did not finish. Every scale has also a
stable name (column `name` of `scales.csv`, link `data/names/<name>`), as
GTFS-Madrid-Bench is named after Madrid: a city added later takes a new level, and the names
already cited do not change.

| Series | Scale | Name | Feeds |
|---|---|---|---|
| `rail` | 3 | `gtfs-france-rail` | the rail core: Réseau SNCF TGV, Intercités et TER (SNCF, ODbL), SNCF Transilien (SNCF, ODbL), Réseau national Trenitalia France (Licence Ouverte 2.0); no shapes |
| `cities` | 1 | `gtfs-bastia` | Bastia (Via Bastia) |
| `cities` | 2 | `gtfs-niort` | Niort (Tanlib) |
| `cities` | 3 | `gtfs-saint-etienne` | Saint-Étienne (STAS) |
| `cities` | 4 | `gtfs-lille` | Lille (Ilévia) |
| `cities` | 5 | `gtfs-toulouse` | Toulouse (Tisséo) |
| `cities` | 6 | `gtfs-rennes` | Rennes (STAR) |
| `cities` | 7 | `gtfs-lyon` | Lyon (TCL, Licence Mobilités) |
| `cities` | 8 | `gtfs-nantes` | Nantes (Naolib) |
| `cities` | 9 | `gtfs-aura` | the regional aggregate of Auvergne-Rhône-Alpes |
| `cities` | 10 | `gtfs-paris` | Paris (Île-de-France Mobilités, Licence Mobilités) |
| `cities` | 11 | `gtfs-france-all` | the whole territory (rule T1, 420 feeds) |

The levels of the cities follow the number of triples generated with the official mapping (the
sizes of the normalised tables are in the same order): Lille
(11.86 M) and Toulouse (12.12 M) are 2 % apart, and the regional aggregate of
Auvergne-Rhône-Alpes (60 M) comes before Paris (118 M). For the challenges on shapes (C6, C7),
the aggregate, with 8.2 M shape points against 3.5 M for Paris, weighs more: no single order
fits every challenge.
| `k` | 10, 50, 100 | `gtfs-france-k10`, `-k50`, `-k100` | the K smallest regional or urban feeds with shapes, by the uncompressed size of their archive: at K = 100, the volume of Saint-Étienne |

**The whole territory (T1)**: every GTFS resource of the catalogue of 2026-11-28 (566
resources of 493 datasets) that is of a public transit dataset, not one of the seven regional
aggregates (« Agrégat des réseaux urbains et interurbains de … », which republish urban
networks), under the ODbL or the Licence Ouverte (or IDFM, by decision), available, archived,
valid at the date and with trips; in a dataset with several resources, the one with the most
trips and the others whose networks are not all in it; then no feed whose networks are all in a
feed with more trips already taken; the rail core first; IDFM without its rail routes (RER,
Transilien: the feed `r80921-norail`). The networks published only inside an aggregate are
missing.

**The k series**: the candidates are the resources above that have shapes, no rail mode, and
are not in the rail core (364); ordered by the uncompressed size of their archive.

### Maps

![The cities series (1 to 8 and 10) in magnifying circles, the rail core (3) with its trains on the tracks and its coaches on the roads, and the regional aggregate of Auvergne-Rhône-Alpes (9)](maps/scales-cities-coaches.png)

The cities series, each city in a magnifying circle at its own scale, drawn from the shapes of
its feed, with its rows of stop times and of shape points. Lille and Lyon have no shapes: for
the maps only (the data of the benchmark are not changed), their circles hold the line traces
that their operators publish, Licence Ouverte 2.0, fetched on 2026-11-28 by WFS `GetFeature`
(GeoJSON):

| City | Layer | Source | SHA-256 |
|---|---|---|---|
| Lille | `dsp_ilevia:ilevia_traceslignes` (bus) | Métropole Européenne de Lille, <https://data.lillemetropole.fr/geoserver/wfs>, record `0a4bc518-fe9c-4fd5-9500-65ca63588b23` | `2596323459ba953784333695a849bc772a485df6a11b0d6822de8c6c01e9b8f6` |
| Lille | `mel_mobilite_et_transport:tramway_lignes` (tram) | idem | `113488463dd4bce09508c797ce3be45ed821681e9b7395817bd96c1a07f08f71` |
| Lille | `mel_plu:od_metro_tram` (metro and tram of the PLUi) | idem, record `ce3f12ab-89d0-4edc-a79d-963207cb53c1` | `155b4e8ff773203d59e0a358a8807ccd182f938adf8c66bc551708ce1120b9c1` |
| Lyon | `sytral:tcl_sytral.tcllignebus_2_0_0` (bus) | SYTRAL Mobilités, <https://data.grandlyon.com/geoserver/sytral/ows>, [Lignes de bus du réseau TCL (v2)](https://data.grandlyon.com/portail/fr/jeux-de-donnees/lignes-bus-reseau-transports-commun-lyonnais-v2/info) | `88b95a1f293c5e2f7dc5d5141d38f5406c5e78e11f46e82d56881c11ac26df60` |
| Lyon | `sytral:tcl_sytral.tcllignetram_2_0_0` (tram) | idem, [Lignes de tramway du réseau TCL (v2)](https://data.grandlyon.com/portail/fr/jeux-de-donnees/lignes-tramway-reseau-transports-commun-lyonnais-v2/info) | `2c9dd817f2ab6b1dfc3f156207ca633182189bf470c29401aa38b77f2d682fc9` |
| Lyon | `sytral:tcl_sytral.tcllignemf_2_0_0` (metro and funiculars, fetched at 19:25) | idem, [Lignes de métro et funiculaire du réseau TCL (v2)](https://data.grandlyon.com/portail/fr/jeux-de-donnees/lignes-metro-funiculaire-reseau-transports-commun-lyonnais-v2/info) | `57aa82e59bd33d008ffbcaefd05883cc83533d5be5fdfc070a0a8e35f6cabb93` |

Then, the regional aggregate of Auvergne-Rhône-Alpes (9), drawn in
place from its shapes; and the rail core (3), which has no shapes. Its rail trips are laid on
the tracks, pair of consecutive stations by pair, and the width of a track is the number of
trips that pass on it (1-49, 50-199, 200-799, 800 and more):

- a pair takes the trace of [Train Nomade](https://transport.data.gouv.fr/datasets/traces-ferroviaires-entre-deux-arrets-en-france-geometrie-longueur-vitesse-ponts-tunnels)
  between the two stations (fastest path on the tracks of OpenStreetMap, in France and to the
  neighbouring countries; stations matched by their UIC code, or within 800 m): 42 % of the
  1,005,901 passages between consecutive stops;
- otherwise it is routed by the shortest path on the open lines of the national rail network
  (shapes of the lines of SNCF Réseau): 47 %;
- otherwise it is drawn straight when shorter than 30 km (the RER on the lines of the RATP): 11 %;
- the 0.2 % left are long links without a path (between two stations abroad, a few long links
  in France), left out.

The coaches of the rail core (SNCF and Transilien, route type 3: 58,051 passages between
consecutive stops) are routed by the shortest path on the roads of ROUTE 500 (IGN, 2021, its
last edition). The map without the coaches, `maps/scales-cities.png`, is still drawn for the
papers.

The inhabitants in the circles are those of the territories of the transport authorities that
own the feed, from the base of the transport authorities of Cerema on 1 January 2026 (ODbL;
`scripts/population.py`, `snapshot/population.csv`).

![The whole territory (11) and the k series, with the overseas feeds in insets](maps/scales-territory.png)

The whole territory (11), every stop of its feeds, and the k series, each feed at its stop
nearest to the median of its stops, by tier of size; the overseas feeds in the insets. The stops
outside metropolitan France and the insets are not drawn (1,977 of 321,004, and the stops at
(0, 0)): stops of coaches and ferries abroad, and coordinates as published that are not those
of the stop, such as a default value of an editing tool (27.1409683, −3.4045606) in r80463
and r81023, (1, 1) in r83787, and a latitude and longitude swapped in r83020.

The maps are drawn by `gtfs_france/maps.py` from the normalised feeds, after `build`
(it needs geopandas, matplotlib, pyproj and scipy, and py7zr for the coach map, which
`requirements.txt` does not list; it downloads the boundaries, the lines of the rail network,
the traces of Train Nomade, the line traces of Lille and Lyon and ROUTE 500 into `data/maps/src/` on first use):

```sh
python3 -m gtfs_france.maps      # maps/scales-{cities,cities-coaches,territory}.png
```

The traces of Train Nomade are recomputed every month: the maps use the copy of 2026-11-02
(SHA-256 `430ad1686a489d524632dc373f557d9e4653d92a77aee84cbefea6864bf0e4f9`).

The maps are produced works of the feeds: they contain information of the feeds of
transport.data.gouv.fr, snapshot of 2026-11-28, made available under the Open Database License
(ODbL) or the Licence Ouverte, and of the feeds of Île-de-France Mobilités and of SYTRAL
Mobilités (TCL), made available under the Licence Mobilités; of the line traces of the
Métropole Européenne de Lille and of SYTRAL Mobilités (Licence Ouverte 2.0); of the « Fichier de formes des
lignes du Réseau Ferré National » of SNCF Réseau (ODbL); and of the traces of Train Nomade
(https://trainnomade.fr), after © the contributors of OpenStreetMap and the timetables of SNCF
Voyageurs (ODbL). Roads: IGN ROUTE 500 (Licence Ouverte). Inhabitants: Cerema, Liste et composition des AOM au 1/1/26 (ODbL). Boundaries: IGN ADMIN EXPRESS
(Licence Ouverte, via [france-geojson](https://github.com/gregoiredavid/france-geojson)),
Natural Earth (public domain).

### Normalisation (untimed, part of the data set)

Every feed is written in the layout of GTFS-Madrid-Bench (`data/feeds/<feed>/`):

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

Every scale (`data/<series>/<scale>/`) has two layouts of the same rows:

- `TABLE-<feed>.csv` for every feed (symbolic links), listed in `FEEDS.csv`: the input of the
  workload `gtfs-france-feeds`, whose RML mapping is the official one once per feed (13 N
  triples maps);
- `concat/TABLE.csv`: the tables of all feeds concatenated, a first column `feed_id`: the input
  of the workload `gtfs-france`, whose mapping is the official one with `{feed_id}` in every IRI
  that is local to a feed and a second join condition on `feed_id` in each of its twelve joins
  (13 triples maps).

The two give the same triples; the harness checks it by fingerprint.

## Licences and redistribution

The code is under the Apache License 2.0 (`LICENSE`). The feeds keep their licences (ODbL 1.0,
Licence Ouverte 1.0 and 2.0, Licence Mobilités for Île-de-France Mobilités and Lyon), given
per feed by the manifest; the feeds under the Licence Mobilités are measured and never
redistributed. Our reading of the licences and the conditions of a redistribution of the
snapshot (Zenodo) are in [DATA-LICENCES.md](DATA-LICENCES.md).

## The challenges

| Workload | Challenge |
|---|---|
| `gtfs-france-<series>-feeds` against `gtfs-france-<series>` | C4: one copy of the mapping per feed |
| `gtfs-france-<series>-lv-join` | C5: a term made of two sources (RML-LV) |
| `gtfs-france-<series>-lists` | C6: a list gathered over rows (RML-CC) |
| `gtfs-france-<series>-shapes`, control `-shapes0` | C7: the join of the shape points with their shape |
| `gtfs-france-catalog` | C8: nested records (RML-LV), the catalogue itself |
| `gtfs-france-cities-fn-subject`, controls `-fn-subject0`, `-nojoin` | C9: a function in a subject map |
| `gtfs-france-cities-raw` | C10: the raw codes of real feeds (RML-FNML) |
| `gtfs_france/expected.py` | C1 to C3, which no RML mapping expresses: their expected outputs |

## Results site and maintenance

The site in `site/` lists every run, with filters by challenge, engine, version, level, status and
campaign, the figures and the maps; it is rebuilt from the CSV files of `results/` by
`python3 scripts/build_site.py` (matplotlib), and deployed by `.github/workflows/pages.yml`. To
preview it locally: `python3 -m http.server -d site 8000`, then <http://localhost:8000/>.

Engine authors submit a new engine or a new version with the
[engine submission form](.github/ISSUE_TEMPLATE/engine-submission.yml); the maintainer measures
the accepted ones every quarter (cut-off dates 1 March, 1 June, 1 September, 1 December), under the rules of
[MAINTENANCE.md](MAINTENANCE.md); [CONTRIBUTING.md](CONTRIBUTING.md) lists the other ways
to contribute.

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
