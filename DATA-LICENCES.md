# GTFS France: the licences of the data

The code of this repository is under the Apache License 2.0 (`LICENSE`); the data keep the
licences of their producers, as below.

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
- **Licence Mobilités** (version of 2021-02-03; IDFM and TCL;
  <https://data.grandlyon.com/portail/fr/assets/licences/Licence_mobilit%C3%A9s_V_02_2021.pdf>,
  English: <https://data.grandlyon.com/portail/fr/assets/licences/Licence_mobilites_V_02_2021_EN.pdf>): based on the ODbL; use is allowed
  (art. 3.1); a redistribution adds a notification of the licensor at every communication
  (art. 5.10), the publication of a derived database of the same nature on the National
  Access Point in the original format (art. 5.6 d), and a dated, non-misleading presentation
  (art. 5.7). The feeds of IDFM and TCL are therefore **never redistributed** (`redistribute = no`):
  the manifest gives their URL and their SHA-256, and each user downloads them.
- **Licence Ouverte 2.0 / Etalab Open Licence 2.0** (`etalab-2.0`; 1.0 for `etalab-1.0`):
  reuse of every kind, with **attribution**: the producer and the date of the last update of the
  data (the column `archived_at`). The Licence Ouverte 2.0 is stated compatible with the ODbL:
  data under it may be combined into a database distributed under the ODbL.

**Redistributing the snapshot** (for instance on Zenodo, to archive the data of a campaign):

- only the feeds with `redistribute = yes` (ODbL and Licence Ouverte);
- the archives as downloaded, or the normalised data, may be deposited **under ODbL 1.0**
  (Zenodo offers `odbl-1.0`) as one database, with `manifest.csv` as the attribution notice
  (producer, licence, page and date of every feed) and this section;
- a deposit of the Licence Ouverte feeds alone may keep the Licence Ouverte 2.0, with their
  attribution;
- the RDF outputs of the mappings, if they are deposited, are derived databases of the ODbL
  feeds: the same licence and notice;
- the code of this repository is under the Apache License 2.0 (`LICENSE`), as kgc-bench; the
  measurements are Produced Works (attribution notice).

This section records our reading of the two licences, to be checked by the depositor; the
licence texts are at <https://opendatacommons.org/licenses/odbl/1-0/> and
<https://www.etalab.gouv.fr/licence-ouverte-open-licence/>.
