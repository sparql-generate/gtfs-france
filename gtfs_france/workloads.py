"""The workloads of GTFS France, registered with the harness of kgc-bench (entry point
``kgc_bench.workloads`` of pyproject.toml, or KGC_BENCH_WORKLOADS=gtfs_france.workloads).
They extend the workloads of GTFS-Madrid-Bench and its variants that kgc-bench keeps
(GTFS, GTFSFeeds, GTFSModule, GTFSFnSubject): the mapping of GTFS-Madrid-Bench with the
feed in every IRI and join, on the real feeds of the snapshot (gtfs_france.snapshot)."""
import json
import os

from harness.workloads import (GTFS, GTFSFeeds, GTFSFnSubject, GTFSModule, Workload,  # noqa: F401
                               _rewrite, to_rml_core)

from gtfs_france import snapshot as S
from gtfs_france.snapshot import ROOT

CHALLENGES = os.path.join(ROOT, "challenges")


class GTFSFrance(Workload):
    """GTFS France: real GTFS feeds of the French National Access Point
    (transport.data.gouv.fr), a dated snapshot rebuilt by gtfs_france/snapshot.py from
    snapshot/manifest.csv; the feeds of every scale are listed in
    snapshot/scales.csv. Three series, one workload each:
    gtfs-france-rail (scale 3: the rail core), gtfs-france-cities (scales 1 to 8: one
    network per level, by the triples of the official mapping, 7 being a regional aggregate;
    9: the whole territory) and
    gtfs-france-k (scale K: the K smallest regional or urban feeds). Every feed is
    normalised to the layout of GTFS-Madrid-Bench (its ten tables and their columns).

    This workload is the one-mapping form: the tables of all feeds of the scale
    concatenated (data/gtfs-france/<series>/<scale>/concat/), a first column feed_id; the official mapping of
    GTFS-Madrid-Bench with the feed in every IRI that is local to a feed
    (http://transport.linkeddata.es/{feed_id}/...) and a second join condition on feed_id
    in each of its referencing object maps: identifiers of GTFS are unique in their feed
    only. 13 triples maps whatever the number of feeds."""
    normalise = True   # fingerprint after the ntnormalise.py of kgc-bench (real data)
    sg_base = "http://transport.linkeddata.es/"
    mapping = GTFS.mapping
    LOCAL = "http://transport.linkeddata.es/madrid/"
    FEED_JOIN = '\n\t\t\trr:joinCondition [ rr:child "feed_id"; rr:parent "feed_id" ];'
    SERIES = ("rail", "cities", "k")

    def __init__(self, series="rail"):
        assert series in self.SERIES, series
        self.series = series
        self.name = "gtfs-france-%s" % series

    def scale_dir(self, scale):
        return os.path.join(S.DATA, self.series, str(scale))

    def data_dir(self, scale):
        return os.path.join(self.scale_dir(scale), "concat")

    def ensure_data(self, scale):
        return os.path.exists(os.path.join(self.data_dir(scale), "STOPS.csv"))

    @classmethod
    def rml(cls, text=None):
        """The official mapping with the feed in its local IRIs and in its joins."""
        import re
        text = text if text is not None else open(cls.mapping, encoding="utf-8").read()
        text = text.replace(cls.LOCAL, "http://transport.linkeddata.es/{feed_id}/")
        text, n = re.subn(r"(\trr:joinCondition \[[^\]]*\];)", lambda m: m.group(1) + cls.FEED_JOIN, text)
        assert n == 12, n
        return text

    def job(self, scale, work):
        d = self.data_dir(scale)
        os.makedirs(work, exist_ok=True)
        rml = self.rml()

        def write(name, text):
            path = os.path.join(work, name)
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
            return path
        return {
            "workload": self.name, "scale": scale, "data": d,
            "rml_absolute": write("mapping-abs.rml.ttl", rml.replace('"/data/', '"%s/' % d)),
            "rml_relative": write("mapping-rel.rml.ttl", rml.replace('"/data/', '"')),
            # SPARQL-Generate runs the mapping translated by rml2sparql-generate only
            "sg_query": None, "sa_query": None, "shexml_mapping": None,
            "sg_base": self.sg_base, "rml_base": self.rml_base,
        }


class GTFSFranceFeeds(GTFSFeeds):
    """GTFS France, one set of files per feed (data/gtfs-france/<series>/<scale>/
    TABLE-<feed>.csv, listed in FEEDS.csv): challenge C4, one copy of the mapping per feed,
    on real feeds (gtfs-feeds is the variant of GTFS-Madrid-Bench: K copies of the data of
    Madrid). The RML mapping is the official one once per feed (13 N triples maps for N
    feeds), generated as GTFSFeeds generates it; its output is that of GTFSFrance(series),
    triple for triple. The hand-written query of gtfs-feeds reads the same layout; it is a
    check of the harness, not a measured configuration."""
    normalise = True   # fingerprint after the ntnormalise.py of kgc-bench (real data)

    def __init__(self, series="rail"):
        assert series in GTFSFrance.SERIES, series
        self.series = series
        self.name = "gtfs-france-%s-feeds" % series

    def data_dir(self, scale):
        return os.path.join(S.DATA, self.series, str(scale))

    def ensure_data(self, scale):
        return os.path.exists(os.path.join(self.data_dir(scale), "FEEDS.csv"))

    def feeds(self, scale):
        import csv
        with open(os.path.join(self.data_dir(scale), "FEEDS.csv"), newline="", encoding="utf-8") as f:
            return [r["feed"] for r in csv.DictReader(f)]


class GTFSFranceModule(GTFSModule):
    """A challenge of GTFS France whose mapping needs an RML module, on the concatenated
    tables of a scale (challenges/<challenge>/: lists, RML-CC; lv-join, RML-LV),
    the feed in every IRI and in every join. SPARQL-Generate runs the translated mapping
    only."""
    normalise = True   # fingerprint after the ntnormalise.py of kgc-bench (real data)

    def __init__(self, challenge, series):
        self.series, self.challenge = series, challenge
        self.name = "gtfs-france-%s-%s" % (series, challenge)
        base = "gtfs-france-" + challenge
        self.mapping = os.path.join(CHALLENGES, challenge, base + ".rml.ttl")
        self.files = os.path.join(CHALLENGES, challenge, base)

    def data_dir(self, scale):
        return GTFSFrance(self.series).data_dir(scale)

    def ensure_data(self, scale):
        return GTFSFrance(self.series).ensure_data(scale)

    def job(self, scale, work):
        j = super().job(scale, work)
        j["sg_query"] = None
        return j


class GTFSFranceShapes(GTFSFrance):
    """A measured candidate of GTFS France, not a challenge (no decisive gap: six of seven
    engines replace the self-join by the row; BURP is over the time limit from Niort on; test
    case RMLTC0033a proposed to the RML Community Group): the join of the shape points with
    their shape. The
    triples maps shapes_0 and shapePoints_0 of the mapping of gtfs-france alone, both on
    SHAPES.csv: shapes_0 links each shape to its points by a referencing object map whose
    parent is shapePoints_0, joined on (feed_id, shape_id), a join of the table with itself
    of sum(n^2) pairs of rows over the shapes. join=False is the control: the same triples,
    the link made by an IRI template on the row itself (gtfs-france-<series>-shapes0)."""

    def __init__(self, series="cities", join=True):
        super().__init__(series)
        self.join = join
        self.name = "gtfs-france-%s-shapes%s" % (series, "" if join else "0")

    @classmethod
    def blocks(cls, text, names):
        """The prefixes and the blocks of the named triples maps of a mapping text."""
        import re
        head = "".join(l for l in text.splitlines(True) if l.startswith("@"))
        starts = [(m.start(), m.group(1)) for m in re.finditer(r"^<(\w+)> a rr:TriplesMap;", text, re.M)]
        out = []
        for i, (pos, name) in enumerate(starts):
            if name in names:
                end = starts[i + 1][0] if i + 1 < len(starts) else len(text)
                out.append(text[pos:end])
        return head + "\n" + "\n".join(out)

    def rml(self, text=None):
        import re
        t = self.blocks(GTFSFrance.rml(text), ("shapes_0", "shapePoints_0"))
        if not self.join:
            t, n = re.subn(
                r"rr:objectMap \[\s*a rr:RefObjectMap;\s*rr:parentTriplesMap <shapePoints_0>;"
                r"\s*rr:joinCondition \[[^\]]*\];\s*rr:joinCondition \[[^\]]*\];\s*\]",
                'rr:objectMap [ a rr:ObjectMap; rr:template "http://transport.linkeddata.es/'
                '{feed_id}/metro/shape_point/{shape_id}-{shape_pt_sequence}" ]', t)
            assert n == 1, n
        return t


class GTFSFranceFnSubject(GTFSFnSubject):
    """Challenge C8 of GTFS France, functions (RML-FNML), a computed IRI in a subject map:
    the subjects of stoptimes_0 and shapePoints_0 of the
    mapping of gtfs-france computed by grel:toUpperCase of their template (GTFSFnSubject on
    the concatenated tables); function=False, the control with the templates; joins=False
    without the three referencing object maps of these triples maps. SPARQL-Generate runs
    the translated mapping only."""
    normalise = True   # fingerprint after the ntnormalise.py of kgc-bench (real data)

    def __init__(self, series="cities", function=True, joins=True):
        super().__init__(function, joins)
        self.series = series
        self.name = "gtfs-france-%s-fn-subject%s%s" % (series, "" if function else "0", "" if joins else "-nojoin")

    def data_dir(self, scale):
        return GTFSFrance(self.series).data_dir(scale)

    def ensure_data(self, scale):
        return GTFSFrance(self.series).ensure_data(scale)

    def job(self, scale, work):
        os.makedirs(work, exist_ok=True)
        self.mapping = os.path.join(work, "gtfs-france.rml.ttl")   # read by graph()
        with open(self.mapping, "w", encoding="utf-8") as f:
            f.write(GTFSFrance.rml())
        j = super().job(scale, work)
        j["sg_query"] = None
        return j


class GTFSFranceRawCodes(GTFSFrance):
    """Challenge C8 of GTFS France, functions (RML-FNML), the raw codes of real feeds.
    exception_type of
    calendar_dates.txt as published (1: service added, 2: removed), mapped to the
    xsd:boolean of the mapping by one function of the RML-FNML test cases,
    grel:string_replace ("2" by "0"), once per row of CALENDAR_DATES.csv. The data: the
    concatenated tables of the scale, CALENDAR_DATES.csv with the raw codes
    (data/gtfs-france/<series>/<scale>/raw/). The mapping: that of gtfs-france in the RML
    of the W3C CG; its output is that of gtfs-france. (The dates YYYYMMDD stay normalised:
    no function of the RML-FNML test cases writes them as YYYY-MM-DD, and a template holds
    references only.)"""
    GREL = "http://users.ugent.be/~bjdmeest/function/grel.ttl#"

    def __init__(self, series="cities"):
        super().__init__(series)
        self.name = "gtfs-france-%s-raw" % series

    def data_dir(self, scale):
        return os.path.join(self.scale_dir(scale), "raw")

    def ensure_data(self, scale):
        import csv
        d, concat = self.data_dir(scale), GTFSFrance(self.series).data_dir(scale)
        if os.path.exists(os.path.join(d, "CALENDAR_DATES.csv")):
            return True
        if not os.path.exists(os.path.join(concat, "CALENDAR_DATES.csv")):
            return False
        os.makedirs(d, exist_ok=True)
        for f in os.listdir(concat):
            if f != "CALENDAR_DATES.csv" and not os.path.lexists(os.path.join(d, f)):
                os.symlink(os.path.join("..", "concat", f), os.path.join(d, f))
        with open(os.path.join(concat, "CALENDAR_DATES.csv"), newline="", encoding="utf-8") as src, \
                open(os.path.join(d, "CALENDAR_DATES.csv.part"), "w", newline="", encoding="utf-8") as dst:
            rd, w = csv.reader(src), csv.writer(dst, lineterminator="\n")
            header = next(rd)
            w.writerow(header)
            i = header.index("exception_type")
            for r in rd:
                r[i] = {"0": "2"}.get(r[i], r[i])
                w.writerow(r)
        os.rename(os.path.join(d, "CALENDAR_DATES.csv.part"), os.path.join(d, "CALENDAR_DATES.csv"))
        return True

    def graph(self, data_prefix):
        import tempfile
        from rdflib import BNode, Graph, Literal, Namespace
        R, G = Namespace("http://w3id.org/rml/"), Namespace(self.GREL)
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "m.ttl")
            with open(src, "w", encoding="utf-8") as f:
                f.write(GTFSFrance.rml().replace('"/data/', '"' + data_prefix))
            g = Graph().parse(to_rml_core(src, os.path.join(tmp, "core.ttl")), format="turtle")
        n = 0
        for om in list(g.subjects(R.reference, Literal("exception_type"))):
            g.remove((om, R.reference, Literal("exception_type")))
            fe = BNode()
            g.add((om, R.functionExecution, fe))
            g.add((om, R["return"], G.stringOut))
            g.add((fe, R.function, G.string_replace))
            for param, value, tt in ((G.valueParam, "exception_type", R.reference),
                                     (G.param_find, "2", R.constant), (G.param_replace, "0", R.constant)):
                inp, ivm = BNode(), BNode()
                g.add((fe, R.input, inp))
                g.add((inp, R.parameter, param))
                g.add((inp, R.inputValueMap, ivm))
                g.add((ivm, tt, Literal(value)))
            n += 1
        assert n == 1, n
        g.bind("rml", R)
        g.bind("grel", G)
        return g

    def job(self, scale, work):
        from rdflib import Graph, Namespace
        d = self.data_dir(scale)
        os.makedirs(work, exist_ok=True)
        R, G = Namespace("http://w3id.org/rml/"), Namespace(self.GREL)
        absolute = self.graph(d + "/")
        # Morph-KGC: the path of every source as a literal, and its names of the parameters
        rename = {G.valueParam: G.valueParameter, G.param_find: G.p_string_find,
                  G.param_replace: G.p_string_replace}
        sources = set(absolute.subjects(R.path, None))
        literal = Graph()
        for prefix, ns in absolute.namespaces():
            literal.bind(prefix, ns)
        for s_, p_, o_ in absolute:
            if s_ in sources:
                continue
            if p_ == R.source and o_ in sources:
                o_ = absolute.value(o_, R.path)
            literal.add((s_, p_, rename.get(o_, o_)))
        paths = {}
        for key, g, name in (("rml_absolute", absolute, "mapping-abs.rml.ttl"),
                             ("rml_relative", self.graph(""), "mapping-rel.rml.ttl"),
                             ("rml_literal_source", literal, "mapping-abs-literal.rml.ttl")):
            paths[key] = os.path.join(work, name)
            g.serialize(paths[key], format="turtle")
        return dict(paths, workload=self.name, scale=scale, data=d, sg_query=None, sa_query=None,
                    shexml_mapping=None, sg_base=self.sg_base, rml_base=self.rml_base)


class GTFSFranceExpressive(Workload):
    """Challenges C1 to C3 of GTFS France, which no RML mapping expresses: the hand-written
    SPARQL-Generate query and, where the language expresses it, the SPARQL Anything query
    and the ShExML mapping (workloads/gtfs-france-existence/), against the expected output
    of the reference program (gtfs_france/expected.py <challenge>, written in
    data/gtfs-france/<series>/<scale>/expected/). The hand-written SPARQL-Generate query is the
    reference of the fingerprints; it is checked against the expected output by
    tests/test_gtfs_france.py and by numbers of the article."""
    normalise = True
    sg_base = "http://transport.linkeddata.es/"
    FILES = {   # challenge: (sg query, sa query, shexml mapping, data: concat or the scale)
        "stops": ("c1-stops.rqg", "sparql-anything/c1-stops.sa.sparql", None, "scale"),
        "geometry": ("c2-geometry.rqg", "sparql-anything/c2-geometry.sa.sparql", None, "concat"),
        "trip-bounds": ("c2-trip-bounds.rqg", "sparql-anything/c2-trip-bounds.sa.sparql", None, "concat"),
        "issues": ("c3-issues.rqg", "sparql-anything/c3-issues.sa.sparql", "shexml/c3-issues.shexml", "scale"),
    }

    def __init__(self, challenge, series):
        self.challenge, self.series = challenge, series
        self.name = "gtfs-france-%s-%s" % (series, challenge)

    def data_dir(self, scale):
        d = GTFSFrance(self.series).scale_dir(scale)
        return os.path.join(d, "concat") if self.FILES[self.challenge][3] == "concat" else d

    def ensure_data(self, scale):
        need = "CATALOG.json" if self.challenge == "issues" else "SHAPES.csv" if self.challenge == "geometry" \
            else "STOP_TIMES.csv" if self.challenge == "trip-bounds" else "FEEDS.csv"
        return os.path.exists(os.path.join(self.data_dir(scale), need))

    AUX = {"geometry": ["c2-shape-points.rqg"]}   # named queries called by the main query

    def job(self, scale, work):
        os.makedirs(work, exist_ok=True)
        sg, sa, shex, _ = self.FILES[self.challenge]
        base = os.path.join(CHALLENGES, "existence")
        for aux in self.AUX.get(self.challenge, []):
            # next to the data, which the harness links into the working directory
            dst = os.path.join(self.data_dir(scale), aux)
            if not os.path.lexists(dst):
                os.symlink(os.path.join(base, aux), dst)
        return {"workload": self.name, "scale": scale, "data": self.data_dir(scale),
                "rml_absolute": None, "rml_relative": None,
                "sg_query": os.path.join(base, sg), "sa_query": os.path.join(base, sa),
                "shexml_mapping": os.path.join(base, shex) if shex else None,
                "sg_base": self.sg_base, "rml_base": self.rml_base}


class GTFSFranceCatalog(Workload):
    """Challenge C7 of GTFS France: the catalogue of the National Access Point (the JSON of
    /api/datasets of the snapshot, data/gtfs-france/catalog/), every resource a
    distribution of its dataset with the licence of its dataset: an RML-LV logical view with
    an iterable field (workloads/gtfs-france-catalog/). scale 1: the catalogue once; scale N:
    the catalogue repeated N times, each copy under ids of its own (copy-<i>-<id>)."""
    normalise = True   # fingerprint after the ntnormalise.py of kgc-bench (real data)
    name = "gtfs-france-catalog"
    mapping = os.path.join(CHALLENGES, "catalog", "gtfs-france-catalog.rml.ttl")

    def data_dir(self, scale):
        return os.path.join(S.DATA, "catalog-nested", str(scale))

    def ensure_data(self, scale):
        d = self.data_dir(scale)
        f = os.path.join(d, "datasets.json")
        if os.path.exists(f):
            return True
        src = os.path.join(S.DATA, "catalog", "datasets-2026-11-28.json")
        if not os.path.exists(src):
            return False
        data = json.load(open(src, encoding="utf-8"))
        out = []
        for i in range(int(scale)):
            for x in data:
                y = {"id": x["id"] if i == 0 else "copy-%d-%s" % (i, x["id"]), "title": x["title"],
                     "licence": x["licence"],
                     "resources": [{"id": r["id"] if i == 0 else "copy-%d-%s" % (i, r["id"]),
                                    "format": r.get("format")} for r in x["resources"]]}
                out.append(y)
        os.makedirs(d, exist_ok=True)
        with open(f + ".part", "w", encoding="utf-8") as g:
            json.dump(out, g, ensure_ascii=False)
        os.rename(f + ".part", f)
        return True

    def job(self, scale, work):
        d = self.data_dir(scale)
        os.makedirs(work, exist_ok=True)
        return {
            "workload": self.name, "scale": scale, "data": d,
            "rml_absolute": _rewrite(self.mapping, os.path.join(work, "mapping-abs.rml.ttl"),
                                     '"datasets.json"', '"%s/datasets.json"' % d),
            "rml_relative": self.mapping, "sg_query": None, "sa_query": None,
            "sg_base": self.sg_base, "rml_base": self.rml_base,
        }


WORKLOADS = [*[GTFSFrance(s) for s in GTFSFrance.SERIES], *[GTFSFranceFeeds(s) for s in GTFSFrance.SERIES],
             *[GTFSFranceModule(c, s) for c in ("lists", "lv-join") for s in ("cities", "k")],
             *[GTFSFranceShapes(s, j) for s in ("cities", "k") for j in (True, False)],
             *[GTFSFranceFnSubject("cities", f, j) for f in (True, False) for j in (True, False)],
             GTFSFranceRawCodes("cities"),
             *[GTFSFranceExpressive(c, s) for c in GTFSFranceExpressive.FILES for s in ("cities", "k")],
             GTFSFranceCatalog()]
