#!/usr/bin/env python3
"""The quarterly campaign of GTFS France, driven by the maintainer from the workstation.

    scripts/quarterly.py collect  [--dry-run]            submission issues -> submissions/submissions.json
    scripts/quarterly.py plan     [--campaign 2027-Q1]   the plan -> results/<campaign>/plan.json
    scripts/quarterly.py launch   [--dry-run]            copy the plan to the server, start it there (detached)
    scripts/quarterly.py status   [--dry-run]            progress of the campaign on the server
    scripts/quarterly.py fetch    [--dry-run]            results of the server -> results/<campaign>/
    scripts/quarterly.py publish  [--preview] [--dry-run]  tests, site, commit, push, comments on the issues

Run on the server by scripts/campaign.sh (standard library only, no network):

    scripts/quarterly.py decide   results/<campaign>/plan.json   the machine and the control set -> campaign.json
    scripts/quarterly.py steps    results/<campaign>/plan.json   the steps to run, one per line (TSV)
    scripts/quarterly.py finish   results/<campaign>/plan.json   mark the campaign finished

Security. The install and run instructions of a submission issue are untrusted text: this script
stores them and never executes them. A submission enters a campaign only when the maintainer
has labelled its issue `accepted` AND its adapter is committed: a row of
submissions/adapters.csv (written by the maintainer at review) naming an engine of the harness
of kgc-bench at the pinned tag.

Incremental campaigns. The measurement context is (1) the machine (CPU model, cores, RAM, OS,
kernel), (2) the data snapshot (snapshot/manifest.csv, snapshot/scales.csv), (3) the harness of
kgc-bench at the pinned tag (its harness/ tree: fingerprint forms, limits), (4) the campaign plan
(scripts/campaign-plan.tsv). When the context of the new campaign equals that of the previous
quarterly campaign, only the (engine, version) pairs that are new since then are run, and the
earlier rows are carried forward (results/<campaign>/carried.csv, with the campaign each row was
measured in). Otherwise, everything is run, and the reasons are written in campaign.json. The
control set (kind "control" of the plan) runs every quarter; a median time of the control that
moves by more than the tolerance (QUARTERLY_TOLERANCE, default 0.10) from the previous campaign
turns the campaign into a full run.

Environment:
    KGC_BENCH_ROOT          the local checkout of kgc-bench (default ../kgc-bench)
    KGC_BENCH_SERVER        the SSH alias of the dedicated server (default bench-server)
    GTFS_FRANCE_SERVER_DIR  the checkout of this repository on the server (default gtfs-france, in its home)
    KGC_BENCH_SERVER_ROOT   the checkout of kgc-bench on the server (default kgc-bench, in its home)
    GTFS_FRANCE_SITE_URL    the URL of the published site (for the comments on the issues)
    GTFS_FRANCE_REPO        owner/name of the GitHub repository (for gh; default: gh's own choice)
    QUARTERLY_TOLERANCE     tolerance of the control set (default 0.10)
"""
import argparse
import csv
import datetime
import hashlib
import json
import os
import platform
import re
import shlex
import subprocess
import sys
import tempfile

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
RESULTS = os.path.join(ROOT, "results")
PLAN_TSV = os.path.join(ROOT, "scripts", "campaign-plan.tsv")
ADAPTERS = os.path.join(ROOT, "submissions", "adapters.csv")
SUBMISSIONS = os.path.join(ROOT, "submissions", "submissions.json")
FORM = os.path.join(ROOT, ".github", "ISSUE_TEMPLATE", "engine-submission.yml")
QUARTER = re.compile(r"^(\d{4})-Q([1-4])$")
CUTOFF_MONTH = {2: 6, 4: 12}   # two campaigns a year, named by the quarter of their cut-off date

# the groups of the plan
GROUPS = {"rml": ["morph-kgc", "flexrml", "sdm-rdfizer", "burp", "rmlmapper", "sg-java-translated",
                  "pysparql-generate-translated"],
          "own": ["sg-java", "pysparql-generate", "sparql-anything"]}
# the variables of kgc-bench's versions.env that pin an engine (a prefix ends with "_")
PIN_VARS = {"morph-kgc": ["MORPH_KGC_"], "flexrml": ["FLEXRML_"], "sdm-rdfizer": ["SDM_RDFIZER_"],
            "burp": ["BURP_"], "rmlmapper": ["RMLMAPPER_"], "sg-java": ["SPARQL_GENERATE_VERSION",
            "SPARQL_GENERATE_SHA256"], "sg-java-translated": ["SPARQL_GENERATE_VERSION", "SPARQL_GENERATE_SHA256",
            "RML2SG_COMMIT"], "pysparql-generate": ["PYSPARQL_GENERATE_"],
            "pysparql-generate-translated": ["PYSPARQL_GENERATE_", "RML2SG_COMMIT"],
            "sparql-anything": ["SPARQL_ANYTHING_"], "shexml": ["SHEXML_"]}
MACHINE_KEYS = ("cpu", "cpus", "ram_gb", "os", "kernel")
BELL = "for i in 1 2 3; do paplay /usr/share/sounds/freedesktop/stereo/bell.oga 2>/dev/null || printf '\\a'; done"


# ---------------------------------------------------------------------------------- helpers
def env(name, default):
    return os.environ.get(name) or default


def sha256_files(paths):
    h = hashlib.sha256()
    for p in paths:
        h.update(os.path.basename(p).encode() + b"\0")
        with open(p, "rb") as f:
            h.update(f.read())
    return h.hexdigest()


def read_json(path):
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def write_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=1, ensure_ascii=False, sort_keys=True)
        f.write("\n")
    os.replace(tmp, path)


def read_csv(path):
    if not os.path.exists(path):
        return []
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def now():
    return datetime.datetime.now().replace(microsecond=0).isoformat()


def current_quarter(today=None):
    """The campaign of the cut-off date last passed: 1 June -> Q2, 1 December -> Q4 (January to
    May: Q4 of the year before)."""
    d = today or datetime.date.today()
    q = max((q for q, m in CUTOFF_MONTH.items() if (d.month, d.day) >= (m, 1)), default=None)
    return "%d-Q%d" % (d.year, q) if q else "%d-Q4" % (d.year - 1)


def quarter_key(cid):
    m = QUARTER.match(cid)
    return (int(m.group(1)), int(m.group(2))) if m else None


class Runner:
    """Runs commands, or prints them with --dry-run. Every command goes through it."""

    def __init__(self, dry_run=False, out=None):
        self.dry_run, self.out, self.log = dry_run, out, []

    def __call__(self, argv, capture=False, check=True, shell=False, stdin=None):
        text = argv if shell else " ".join(shlex.quote(a) for a in argv)
        self.log.append(text)
        if self.dry_run:
            print("[dry-run] " + text, file=self.out or sys.stdout)
            return ""
        r = subprocess.run(argv, shell=shell, check=check, text=True, input=stdin,
                           stdout=subprocess.PIPE if capture else None)
        return r.stdout if capture else ""


# ---------------------------------------------------------------------------------- the plan file
def read_plan(path=PLAN_TSV):
    rows = []
    with open(path, encoding="utf-8") as f:
        lines = [ln for ln in f if ln.strip() and not ln.startswith("#")]
    for r in csv.DictReader(lines, delimiter="\t"):
        r = {k: (v or "").strip() for k, v in r.items()}
        r["env"] = "" if r["env"] == "-" else r["env"]
        rows.append(r)
    return rows


def groups_with(adapters):
    g = {k: list(v) for k, v in GROUPS.items()}
    for a in adapters:
        grp = (a.get("group") or "rml").strip()
        if a.get("engine") and a["engine"] not in g.setdefault(grp, []):
            g[grp].append(a["engine"])
    return g


def expand(spec, groups):
    """'@rml -morph-kgc' -> the engine names, in order."""
    out = []
    for w in spec.split():
        if w.startswith("@"):
            out += [e for e in groups.get(w[1:], []) if e not in out]
        elif w.startswith("-"):
            out = [e for e in out if e != w[1:]]
        elif w not in out:
            out.append(w)
    return out


def steps_of(plan_rows, groups, engines=None, kind="run"):
    """The steps of a kind, each with its engines (restricted to `engines` when given); a step
    left without an engine is dropped."""
    defaults = next((r["env"] for r in plan_rows if r["kind"] == "defaults"), "")
    out = []
    for r in plan_rows:
        if r["kind"] != kind:
            continue
        es = expand(r["engines"], groups)
        if engines is not None:
            es = [e for e in es if e in engines]
        if es:
            out.append(dict(id=r["id"], challenge=r["challenge"], workloads=r["workloads"], scales=r["scales"],
                            engines=" ".join(es), env=" ".join(x for x in (defaults, r["env"]) if x)))
    return out


# ---------------------------------------------------------------------------------- the context
def machine_facts():
    """The machine this runs on, as the harness of kgc-bench records it in machine.json."""
    cpu = ""
    try:
        with open("/proc/cpuinfo", encoding="utf-8") as f:
            cpu = next((ln.split(":", 1)[1].strip() for ln in f if ln.startswith("model name")), "")
    except OSError:
        pass
    ram = None
    try:
        with open("/proc/meminfo", encoding="utf-8") as f:
            kb = next(int(ln.split()[1]) for ln in f if ln.startswith("MemTotal"))
        ram = round(kb / 1024 / 1024, 1)
    except (OSError, StopIteration):
        pass
    osname = platform.system()
    try:
        with open("/etc/os-release", encoding="utf-8") as f:
            osname = next((ln.split("=", 1)[1].strip().strip('"') for ln in f if ln.startswith("PRETTY_NAME=")), osname)
    except OSError:
        pass
    return dict(cpu=cpu, cpus=os.cpu_count(), ram_gb=ram, os=osname, kernel=platform.release())


def same_machine(a, b):
    """-> [] or the differences between two machines (RAM within 1 GB)."""
    if not a or not b:
        return ["no earlier record of the machine"]
    diffs = []
    for k in MACHINE_KEYS:
        x, y = a.get(k), b.get(k)
        if k == "ram_gb" and x is not None and y is not None and abs(float(x) - float(y)) <= 1.0:
            continue
        if x != y:
            diffs.append("machine: %s %s -> %s" % (k, x, y))
    return diffs


def kgc_tag(pyproject=os.path.join(ROOT, "pyproject.toml")):
    with open(pyproject, encoding="utf-8") as f:
        m = re.search(r"kgc-bench\s*@\s*git\+\S+?@([\w.\-]+)", f.read())
    return m.group(1) if m else None


def git_out(repo, *args):
    try:
        return subprocess.run(["git", "-C", repo] + list(args), check=True, text=True,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL).stdout
    except (subprocess.CalledProcessError, FileNotFoundError):
        return None


def pins_from(versions_env, patch_trees, engines, adapters=()):
    """-> {engine: pin}: the lines of versions.env that pin the engine, and the tree of its patches."""
    vals = {}
    for ln in (versions_env or "").splitlines():
        m = re.match(r"^([A-Z0-9_]+)=(.*)$", ln.strip())
        if m:
            vals[m.group(1)] = m.group(2)
    extra = {a["engine"]: (a.get("pin_vars") or "").split() for a in adapters if a.get("engine")}
    pins = {}
    for e in engines:
        keys = PIN_VARS.get(e) or extra.get(e) or [e.upper().replace("-", "_") + "_"]
        sel = sorted("%s=%s" % (k, v) for k, v in vals.items()
                     if any(k == p or (p.endswith("_") and k.startswith(p)) for p in keys))
        if patch_trees.get(e):
            sel.append("patches=%s" % patch_trees[e])
        pins[e] = "; ".join(sel) or "unpinned"
    return pins


def workstation_context(kgc_root, plan_rows, groups):
    """The context known on the workstation (the machine is read on the server)."""
    tag = kgc_tag()
    tree = (git_out(kgc_root, "rev-parse", "%s:harness" % tag) or "").strip() if tag else ""
    venv = git_out(kgc_root, "show", "%s:versions.env" % tag) if tag else None
    engines = sorted({e for k in ("run", "control") for s in steps_of(plan_rows, groups, kind=k) for e in s["engines"].split()})
    trees = {}
    for e in engines:
        t = git_out(kgc_root, "rev-parse", "%s:scripts/patches/%s" % (tag, e)) if tag else None
        if t:
            trees[e] = t.strip()[:12]
    ctx = dict(snapshot=sha256_files([os.path.join(ROOT, "snapshot", "manifest.csv"),
                                      os.path.join(ROOT, "snapshot", "scales.csv")]),
               kgc_bench=dict(tag=tag, harness=tree), plan=sha256_files([PLAN_TSV]))
    return ctx, pins_from(venv, trees, engines, read_csv(ADAPTERS))


def compare_context(new, old):
    """-> the reasons for a full run, [] when the context known on the workstation is unchanged."""
    if not old:
        return ["no earlier quarterly campaign with a recorded context"]
    why = []
    if new.get("snapshot") != old.get("snapshot"):
        why.append("data snapshot changed (snapshot/manifest.csv, snapshot/scales.csv)")
    nk, ok = new.get("kgc_bench") or {}, old.get("kgc_bench") or {}
    if nk.get("harness") != ok.get("harness"):
        why.append("harness of kgc-bench changed (%s %s -> %s %s): fingerprint forms or limits may differ"
                   % (ok.get("tag"), (ok.get("harness") or "")[:12], nk.get("tag"), (nk.get("harness") or "")[:12]))
    if new.get("plan") != old.get("plan"):
        why.append("campaign plan changed (scripts/campaign-plan.tsv)")
    return why


def previous_campaign(campaign, results=RESULTS):
    """-> (id, campaign.json) of the latest finished quarterly campaign before `campaign`."""
    best = None
    key = quarter_key(campaign)
    for name in os.listdir(results) if os.path.isdir(results) else []:
        k = quarter_key(name)
        rec = read_json(os.path.join(results, name, "campaign.json"))
        if k and k < key and rec and rec.get("status") == "finished" and (best is None or k > best[0]):
            best = (k, name, rec)
    return (best[1], best[2]) if best else (None, None)


def control_medians(rows):
    """{workload@scale@engine: (status, median seconds)} of the control set."""
    out = {}
    for r in rows:
        t = r.get("wall_median_s") or r.get("wall_s")
        out["%s@%s@%s" % (r["workload"], r["scale"], r["engine"])] = (r.get("status"), float(t) if t else None)
    return out


def make_plan(campaign, context, pins, previous, previous_record, previous_control, plan_rows, groups,
              submissions=(), force=False, tolerance=0.10):
    """The plan of a campaign (pure: no file, no command). previous_record is the campaign.json of
    the previous quarterly campaign, previous_control the rows of its control set."""
    reasons = compare_context(context, previous_record.get("context") if previous_record else None)
    if force:
        reasons = ["full run asked by the maintainer (--full)"] + reasons
    old_pins = (previous_record or {}).get("pins") or {}
    new = sorted(e for e, p in pins.items() if old_pins.get(e) != p)
    ready = [s for s in submissions if s.get("ready")]
    for s in ready:
        if s.get("adapter") and s["adapter"] not in new and s["adapter"] in pins and old_pins.get(s["adapter"]) != pins[s["adapter"]]:
            new.append(s["adapter"])
    control_engines = sorted({e for s in steps_of(plan_rows, groups, kind="control") for e in s["engines"].split()})
    changed_control = [e for e in control_engines if e in new]
    return dict(
        campaign=campaign, created=now(), previous=previous, context=context, pins=pins,
        previous_machine=((previous_record or {}).get("context") or {}).get("machine"),
        mode="full" if reasons else "incremental", reasons=reasons,
        engines_new=sorted(new),
        steps_incremental=steps_of(plan_rows, groups, engines=set(new)),
        steps_full=steps_of(plan_rows, groups),
        control=dict(steps=steps_of(plan_rows, groups, kind="control"), tolerance=tolerance,
                     previous=control_medians(previous_control or []), engine_changed=changed_control),
        submissions=[dict(issue=s.get("issue"), engine=s.get("engine"), version=s.get("version"),
                          adapter=s.get("adapter")) for s in ready])


def drift(plan, control_rows):
    """-> the reasons for a full run that the control set gives ([] when within the tolerance)."""
    c = plan.get("control") or {}
    tol = float(c.get("tolerance", 0.10))
    if c.get("engine_changed"):
        return ["the engine of the control set has a new version (%s): the control is not comparable"
                % ", ".join(c["engine_changed"])]
    old, new = c.get("previous") or {}, control_medians(control_rows)
    if not old:
        return ["no control set in the previous campaign"]
    why = []
    for k, (st, t) in sorted(old.items()):
        st2, t2 = new.get(k, (None, None))
        w, s, e = k.split("@")
        if st != "ok" or st2 != "ok" or not t or not t2:
            why.append("control %s %s %s: status %s -> %s" % (e, w, s, st, st2))
        elif abs(t2 / t - 1) > tol:
            why.append("control %s %s %s: median %.2f s -> %.2f s (%+.0f %%, tolerance ±%.0f %%)"
                       % (e, w, s, t, t2, 100 * (t2 / t - 1), 100 * tol))
    return why


def view_rows(results, campaign):
    """The rows of the view of a quarterly campaign: measured in it, then carried forward."""
    d = os.path.join(results, campaign)
    rows = [dict(r, measured_in=campaign) for r in read_csv(os.path.join(d, "perf.csv"))]
    rows += [dict(r, measured_in=r.get("measured_in") or campaign) for r in read_csv(os.path.join(d, "carried.csv"))]
    return rows


def carry(previous_view, new_rows):
    """The rows of the previous view that the new campaign did not measure again (same workload,
    scale, engine and version), each with the campaign it was measured in."""
    seen = {(r["workload"], r["scale"], r["engine"], r.get("version", "")) for r in new_rows}
    return [r for r in previous_view if (r["workload"], r["scale"], r["engine"], r.get("version", "")) not in seen]


def write_carried(results, campaign, previous):
    rows = carry(view_rows(results, previous), read_csv(os.path.join(results, campaign, "perf.csv")))
    path = os.path.join(results, campaign, "carried.csv")
    if not rows:
        if os.path.exists(path):
            os.remove(path)
        return 0
    cols = list(rows[0].keys())
    for r in rows:
        cols += [k for k in r if k not in cols]
    if "measured_in" in cols:
        cols.remove("measured_in")
    cols.append("measured_in")
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)
    return len(rows)


# ---------------------------------------------------------------------------------- issues
def form_fields(path=FORM):
    """{label: id} of the issue form (read without a YAML library: label lines follow id lines)."""
    out, cur = {}, None
    with open(path, encoding="utf-8") as f:
        for ln in f:
            m = re.match(r"^\s*id:\s*(\S+)", ln)
            if m:
                cur = m.group(1)
            m = re.match(r"^\s{6}label:\s*(.+?)\s*$", ln)
            if m and cur:
                out[m.group(1)] = cur
                cur = None
    return out


def parse_issue_body(body, fields=None):
    """The fields of a rendered issue form ('### Label' then the value); '_No response_' is empty;
    a checkbox field is the list of its checked options."""
    fields = fields or form_fields()
    out, label, buf = {}, None, []

    def flush():
        if label is None:
            return
        key = fields.get(label, re.sub(r"\W+", "_", label.lower()).strip("_"))
        text = "\n".join(buf).strip()
        if text == "_No response_":
            text = ""
        boxes = re.findall(r"^- \[([ xX])\] (.+)$", text, re.M)
        if boxes and len(boxes) == len([ln for ln in text.splitlines() if ln.strip()]):
            out[key] = [t.strip() for c, t in boxes if c in "xX"]
            out[key + "_all"] = len(boxes)
        else:
            m = re.match(r"^```\w*\n(.*?)\n```$", text, re.S)
            out[key] = m.group(1) if m else text

    for ln in (body or "").replace("\r\n", "\n").split("\n"):
        m = re.match(r"^###\s+(.+?)\s*$", ln)
        if m:
            flush()
            label, buf = m.group(1), []
        else:
            buf.append(ln)
    flush()
    return out


def adapter_known(kgc_root, tag, engine):
    """The engine has an adapter in the harness of kgc-bench at the pinned tag."""
    if not tag or not engine:
        return False
    out = git_out(kgc_root, "grep", "-l", "-F", '"%s"' % engine, tag, "--", "harness")
    return bool(out and out.strip())


def submissions_from(issues, adapters, known):
    """One submission per issue. known(engine) -> the adapter is in kgc-bench (or this repo)."""
    by_issue = {str(a.get("issue")): a for a in adapters}
    subs = []
    for it in issues:
        f = parse_issue_body(it.get("body", ""))
        labels = sorted(lb["name"] if isinstance(lb, dict) else lb for lb in it.get("labels", []))
        a = by_issue.get(str(it.get("number")))
        problems = []
        accepted = "accepted" in labels
        if not accepted:
            problems.append("not yet accepted (label `accepted`)")
        agreement = f.get("agreement") or []
        if len(agreement) < f.get("agreement_all", 4):
            problems.append("measurement rules not all accepted")
        if not a:
            problems.append("no adapter row in submissions/adapters.csv")
        elif not known(a["engine"]):
            problems.append("adapter %s not found in the harness of kgc-bench at the pinned tag" % a["engine"])
        subs.append(dict(issue=it.get("number"), url=it.get("url"), title=it.get("title"),
                         author=(it.get("author") or {}).get("login") if isinstance(it.get("author"), dict) else it.get("author"),
                         labels=labels, type=f.get("type", ""), engine=f.get("engine", ""), version=f.get("version", ""),
                         release_url=f.get("release_url", ""), licence=f.get("licence", ""),
                         install=f.get("install", ""), run=f.get("run", ""), modules=f.get("modules", []),
                         features=f.get("features", ""), contact=f.get("contact", ""),
                         preview=f.get("preview", "").startswith("Yes"), accepted=accepted,
                         adapter=a["engine"] if a else None, ready=not problems, problems=problems))
    return subs


# ---------------------------------------------------------------------------------- the server
class Server:
    """One SSH master connection for all the commands of a step: the maintainer touches the
    security key once, when it opens. Never two connections at a time."""

    def __init__(self, run, host=None):
        self.run = run
        self.host = host or env("KGC_BENCH_SERVER", "bench-server")
        self.ctl = os.path.join(tempfile.gettempdir(), "gtfs-france-ssh-%s" % os.getuid())
        self.opts = ["-o", "ControlPath=%s" % self.ctl]

    def __enter__(self):
        self.run(BELL, shell=True, check=False)
        self.run(["ssh", "-o", "ControlMaster=yes", "-o", "ControlPersist=yes", "-fN"] + self.opts + [self.host])
        return self

    def __exit__(self, *exc):
        self.run(["ssh"] + self.opts + ["-O", "exit", self.host], check=False)

    def ssh(self, command, capture=False):
        return self.run(["ssh"] + self.opts + [self.host, command], capture=capture)

    def rsync(self, args):
        return self.run(["rsync", "-e", "ssh " + " ".join(self.opts)] + args)


def server_dirs():
    return env("GTFS_FRANCE_SERVER_DIR", "gtfs-france"), env("KGC_BENCH_SERVER_ROOT", "kgc-bench")


def unit_name(campaign):
    return "gtfs-france-%s" % campaign.lower()


def launch(campaign, run):
    plan = read_json(os.path.join(RESULTS, campaign, "plan.json"))
    if not plan:
        sys.exit("no results/%s/plan.json: run `quarterly.py plan` first" % campaign)
    rdir, kgc = server_dirs()
    tag = plan["context"]["kgc_bench"]["tag"]
    files = subprocess.run(["git", "-C", ROOT, "ls-files"], check=True, text=True, stdout=subprocess.PIPE).stdout.split("\n")
    files = [f for f in files if f and not f.startswith(("results/", "maps/", "site/", ".github/", "submissions/"))]
    files.append("results/%s/plan.json" % campaign)
    lst = os.path.join(tempfile.gettempdir(), "gtfs-france-files-%s.txt" % campaign)
    if not run.dry_run:
        with open(lst, "w", encoding="utf-8") as f:
            f.write("\n".join(files) + "\n")
    # the server's kgc-bench must be at the pinned tag (the maintainer updates it, by hand, if not)
    cmd = ("set -e; cd %s; test \"$(git -C \"$HOME\"/%s describe --tags --exact-match)\" = %s "
           "|| { echo 'kgc-bench on the server is not at %s' >&2; exit 4; }; "
           "systemctl --user reset-failed %s 2>/dev/null || true; "
           "systemd-run --user --unit=%s --collect --same-dir --property=KillMode=control-group "
           "--setenv=KGC_BENCH_ROOT=\"$HOME\"/%s /bin/sh scripts/campaign.sh results/%s/plan.json"
           % (shlex.quote(rdir), shlex.quote(kgc), shlex.quote(tag), tag, unit_name(campaign), unit_name(campaign),
              shlex.quote(kgc), campaign))
    with Server(run) as s:
        s.rsync(["-a", "--files-from=%s" % lst, ROOT + "/", "%s:%s/" % (s.host, rdir)])
        s.ssh(cmd)
    if not run.dry_run:
        print("launched %s on %s (systemd unit %s); `quarterly.py status` to follow it"
              % (campaign, env("KGC_BENCH_SERVER", "bench-server"), unit_name(campaign)))


def status(campaign, run):
    rdir, _ = server_dirs()
    with Server(run) as s:
        out = s.ssh("systemctl --user --no-pager status %s 2>&1 | head -n 5; echo; tail -n 25 %s/results/%s/public.log 2>/dev/null; "
                    "cat %s/results/%s/campaign.json 2>/dev/null | head -c 2000"
                    % (unit_name(campaign), shlex.quote(rdir), campaign, shlex.quote(rdir), campaign), capture=True)
    if out:
        print(out)


def fetch(campaign, run):
    rdir, _ = server_dirs()
    dest = os.path.join(RESULTS, campaign)
    with Server(run) as s:
        s.rsync(["-a", "--prune-empty-dirs", "--exclude", "tmp/", "--exclude", "work/", "--include", "*/",
                 "--include", "*.csv", "--include", "*.json", "--include", "*.log", "--exclude", "*",
                 "%s:%s/results/%s/" % (s.host, rdir, campaign), dest + "/"])
    if run.dry_run:
        print("[dry-run] then: carried.csv from the previous campaign when campaign.json says incremental")
        return
    rec = read_json(os.path.join(dest, "campaign.json")) or {}
    if rec.get("mode") == "incremental" and rec.get("previous"):
        n = write_carried(RESULTS, campaign, rec["previous"])
        print("carried forward %d rows from %s" % (n, rec["previous"]))
    print("fetched results/%s (status %s, mode %s)" % (campaign, rec.get("status"), rec.get("mode")))


# ---------------------------------------------------------------------------------- publish
def summary(campaign, sub, rows):
    """A Markdown summary of the rows of a submission, for its issue."""
    mine = [r for r in rows if r["campaign"] == campaign and r["engine"] == sub.get("adapter")]
    if not mine:
        return "No row of `%s` in campaign %s." % (sub.get("adapter"), campaign)
    lines = ["Results of `%s` in campaign %s (provisional until the campaign is published):" % (sub.get("adapter"), campaign), "",
             "| workload | scale | version | status | time (s) | memory (MB) | measured in |", "|---|---|---|---|---|---|---|"]
    for r in mine:
        lines.append("| %s | %s | %s | %s | %s | %s | %s |" % (
            r["workload"], r["scale"], r["vlabel"], r["status"], "%.1f" % r["t"] if r["t"] is not None else "",
            "%.0f" % r["rss"] if r["rss"] is not None else "", r["measured_in"]))
    return "\n".join(lines)


def publish(campaign, run, preview=False, keep_open=False):
    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    import site_model as model  # noqa: E402
    subs = (read_json(os.path.join(RESULTS, campaign, "plan.json")) or {}).get("submissions") or []
    allsubs = {s["issue"]: s for s in (read_json(SUBMISSIONS) or [])}
    rows = model.load(ROOT)["rows"]
    site = env("GTFS_FRANCE_SITE_URL", "https://sparql-generate.github.io/gtfs-france/")
    repo = ["--repo", os.environ["GTFS_FRANCE_REPO"]] if os.environ.get("GTFS_FRANCE_REPO") else []
    py = sys.executable
    if not preview:
        run([py, "-m", "pytest", "-q", os.path.join(ROOT, "tests")])
        run([py, os.path.join(ROOT, "scripts", "build_site.py")])     # the served directory site/
        run(["git", "-C", ROOT, "add", "results/%s" % campaign, "submissions", "site"])
        run(["git", "-C", ROOT, "commit", "-m", "Results of the campaign %s" % campaign], check=False)
        run(["git", "-C", ROOT, "push"])
    for s in subs:
        full = dict(allsubs.get(s["issue"], {}), **s)
        if preview and not full.get("preview"):
            continue
        body = summary(campaign, full, rows)
        body += ("\n\nThese results are shown to you before publication: you can answer in this issue for two weeks."
                 if preview else "\n\nThe results are published on %sresults.html#camp=%s&eng=%s" % (site, campaign, full.get("adapter")))
        bf = os.path.join(tempfile.gettempdir(), "gtfs-france-issue-%s.md" % s["issue"])
        if not run.dry_run:
            with open(bf, "w", encoding="utf-8") as f:
                f.write(body + "\n")
        else:
            print("[dry-run] comment on #%s:\n%s" % (s["issue"], body))
        run(["gh", "issue", "comment", str(s["issue"]), "--body-file", bf] + repo)
        if preview:
            run(["gh", "issue", "edit", str(s["issue"]), "--add-label", "results-preview"] + repo)
        else:
            run(["gh", "issue", "edit", str(s["issue"]), "--add-label", "measured", "--remove-label", "accepted"] + repo)
            if not keep_open:
                run(["gh", "issue", "close", str(s["issue"])] + repo)


# ---------------------------------------------------------------------------------- commands
def cmd_collect(a, run):
    repo = ["--repo", os.environ["GTFS_FRANCE_REPO"]] if os.environ.get("GTFS_FRANCE_REPO") else []
    argv = ["gh", "issue", "list", "--label", "engine-submission", "--state", "open", "--limit", "200",
            "--json", "number,title,labels,body,author,url"] + repo
    if a.from_json:
        with open(a.from_json, encoding="utf-8") as f:
            issues = json.load(f)
    else:
        out = run(argv, capture=True)
        if run.dry_run:
            return
        issues = json.loads(out or "[]")
    kgc, tag = env("KGC_BENCH_ROOT", os.path.join(ROOT, "..", "kgc-bench")), kgc_tag()
    subs = submissions_from(issues, read_csv(ADAPTERS), lambda e: adapter_known(kgc, tag, e))
    write_json(SUBMISSIONS, subs)
    for s in subs:
        print("#%s %s %s: %s" % (s["issue"], s["engine"], s["version"], "ready" if s["ready"] else "; ".join(s["problems"])))
    print("%d submissions, %d ready -> %s" % (len(subs), sum(s["ready"] for s in subs), os.path.relpath(SUBMISSIONS, ROOT)))


def cmd_plan(a, run):
    campaign = a.campaign or current_quarter()
    kgc = env("KGC_BENCH_ROOT", os.path.join(ROOT, "..", "kgc-bench"))
    plan_rows = read_plan()
    adapters = read_csv(ADAPTERS)
    subs = read_json(SUBMISSIONS) or []
    groups = groups_with([x for x in adapters if any(s.get("ready") and s.get("adapter") == x["engine"] for s in subs)])
    ctx, pins = workstation_context(kgc, plan_rows, groups)
    prev, rec = previous_campaign(campaign)
    prev_control = read_csv(os.path.join(RESULTS, prev, "control", "perf.csv")) if prev else []
    plan = make_plan(campaign, ctx, pins, prev, rec, prev_control, plan_rows, groups, subs, force=a.full,
                     tolerance=float(env("QUARTERLY_TOLERANCE", "0.10")))
    path = os.path.join(RESULTS, campaign, "plan.json")
    if run.dry_run:
        print(json.dumps(plan, indent=1, ensure_ascii=False))
        return
    write_json(path, plan)
    print("%s: %s%s; new (engine, version): %s; %d steps (incremental), %d (full) -> %s" % (
        campaign, plan["mode"], " (%s)" % "; ".join(plan["reasons"]) if plan["reasons"] else "",
        ", ".join(plan["engines_new"]) or "none", len(plan["steps_incremental"]), len(plan["steps_full"]),
        os.path.relpath(path, ROOT)))


def cmd_decide(a, run):
    """On the server: the machine (before the control set), or the control set (--control)."""
    plan = read_json(a.plan)
    d = os.path.dirname(os.path.abspath(a.plan))
    rpath = os.path.join(d, "campaign.json")
    rec = read_json(rpath) or dict(campaign=plan["campaign"], previous=plan.get("previous"), started=now(),
                                   status="running", pins=plan["pins"], mode=plan["mode"],
                                   reasons=list(plan["reasons"]), submissions=plan.get("submissions", []))
    if not a.control:
        m = machine_facts()
        rec["context"] = dict(plan["context"], machine=m)
        if plan.get("previous"):
            for why in same_machine(plan.get("previous_machine"), m):
                if why not in rec["reasons"]:
                    rec["reasons"].append(why)
    else:
        why = drift(plan, read_csv(os.path.join(d, "control", "perf.csv")))
        rec["control"] = dict(tolerance=plan["control"]["tolerance"], reasons=why)
        for w in why:
            if w not in rec["reasons"]:
                rec["reasons"].append(w)
    rec["mode"] = "full" if rec["reasons"] else "incremental"
    rec["engines_run"] = sorted({e for s in plan["steps_" + rec["mode"]] for e in s["engines"].split()})
    write_json(rpath, rec)
    print("%s: %s%s" % (rec["campaign"], rec["mode"], " (%s)" % "; ".join(rec["reasons"]) if rec["reasons"] else ""))


def cmd_steps(a, run):
    plan = read_json(a.plan)
    if a.kind == "control":
        steps = plan["control"]["steps"]
    else:
        rec = read_json(os.path.join(os.path.dirname(os.path.abspath(a.plan)), "campaign.json")) or {}
        steps = plan["steps_" + rec.get("mode", plan["mode"])]
    for s in steps:
        print("\t".join([s["id"], s["workloads"], s["scales"], s["engines"], s["env"] or "-"]))


def cmd_finish(a, run):
    p = os.path.join(os.path.dirname(os.path.abspath(a.plan)), "campaign.json")
    rec = read_json(p)
    rec["status"], rec["finished"] = "finished", now()
    write_json(p, rec)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("collect", "plan", "launch", "status", "fetch", "publish"):
        p = sub.add_parser(name)
        p.add_argument("--campaign", help="YYYY-Qn (default: the quarter of the cut-off date last passed)")
        p.add_argument("--dry-run", action="store_true", help="print the commands, run none")
        if name == "collect":
            p.add_argument("--from-json", help="the output of `gh issue list --json …`, saved (no network)")
        if name == "plan":
            p.add_argument("--full", action="store_true", help="a full run whatever the context")
        if name == "publish":
            p.add_argument("--preview", action="store_true", help="only post the results to the authors who asked to see them first")
            p.add_argument("--keep-open", action="store_true", help="label the issues measured, do not close them")
    for name in ("decide", "steps", "finish"):
        p = sub.add_parser(name)
        p.add_argument("plan")
        if name == "decide":
            p.add_argument("--control", action="store_true")
        if name == "steps":
            p.add_argument("--kind", choices=("run", "control"), default="run")
    a = ap.parse_args(argv)
    run = Runner(dry_run=getattr(a, "dry_run", False))
    campaign = getattr(a, "campaign", None) or current_quarter()
    if a.cmd == "collect":
        cmd_collect(a, run)
    elif a.cmd == "plan":
        cmd_plan(a, run)
    elif a.cmd == "launch":
        launch(campaign, run)
    elif a.cmd == "status":
        status(campaign, run)
    elif a.cmd == "fetch":
        fetch(campaign, run)
    elif a.cmd == "publish":
        publish(campaign, run, preview=a.preview, keep_open=a.keep_open)
    elif a.cmd == "decide":
        cmd_decide(a, run)
    elif a.cmd == "steps":
        cmd_steps(a, run)
    elif a.cmd == "finish":
        cmd_finish(a, run)
    return run


if __name__ == "__main__":
    main()
