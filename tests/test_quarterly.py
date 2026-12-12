"""The quarterly cycle (scripts/quarterly.py): issue forms, the incremental plan, the control set,
the rows carried forward, and the commands of launch and publish in --dry-run (nothing is run:
no GitHub, no server)."""
import csv
import io
import json
import os
import re
import subprocess
import sys

import pytest

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import quarterly as Q  # noqa: E402
import site_model as M  # noqa: E402

BODY = """### Submission type

New version of a listed engine

### Engine name

Morph-KGC

### Version, tag or commit

2.11.0

### Release URL

https://pypi.org/project/morph-kgc/2.11.0/

### Licence

Apache-2.0

### How to build or install it (pinned and reproducible)

```shell
pip install morph-kgc==2.11.0
```

### Command line

```shell
python3 -m morph_kgc config.ini
```

### RML modules supported

- [X] RML-Core
- [X] RML-IO (sources and targets)
- [ ] RML-LV (logical views; C5, C7)
- [ ] RML-CC (collections and containers; C6)
- [X] RML-FNML (functions; C8)
- [ ] RML-star
- [ ] R2RML / legacy RML (rml.io namespace)

### Other features or known limitations

_No response_

### Contact and maintainer

The authors

### Results before publication

Yes, show us the results before publication

### Measurement rules

- [X] I accept the limits of a run (the same memory and time limits for every engine, stated with the results).
- [X] I accept the first-failure rule (an engine over a limit at one scale is not run at the larger scales of the same workload).
- [X] I accept that outputs are checked by fingerprint against the reference output, and that an output that differs is reported as such (it can be contested with a result dispute).
- [X] I accept that the results, the version measured and the adapter are public.
"""


def test_form_fields_cover_the_form():
    ids = re.findall(r"^\s+id:\s*(\S+)", open(Q.FORM, encoding="utf-8").read(), re.M)
    assert sorted(Q.form_fields().values()) == sorted(ids)


def test_parse_issue_body():
    f = Q.parse_issue_body(BODY)
    assert f["type"] == "New version of a listed engine"
    assert f["engine"] == "Morph-KGC" and f["version"] == "2.11.0" and f["licence"] == "Apache-2.0"
    assert f["install"] == "pip install morph-kgc==2.11.0"
    assert f["modules"] == ["RML-Core", "RML-IO (sources and targets)", "RML-FNML (functions; C8)"]
    assert f["features"] == ""
    assert len(f["agreement"]) == 4 and f["agreement_all"] == 4


def test_submissions_need_acceptance_and_an_adapter():
    issues = [dict(number=7, title="[engine] Morph-KGC 2.11.0", body=BODY, labels=[{"name": "engine-submission"}, {"name": "accepted"}]),
              dict(number=8, title="[engine] X 1.0", body=BODY.replace("Morph-KGC", "X"), labels=[{"name": "engine-submission"}]),
              dict(number=9, title="[engine] Y 1.0", body=BODY, labels=[{"name": "accepted"}])]
    adapters = [dict(issue="7", engine="morph-kgc-2.11", group="rml"), dict(issue="9", engine="y-engine", group="rml")]
    subs = {s["issue"]: s for s in Q.submissions_from(issues, adapters, lambda e: e == "morph-kgc-2.11")}
    assert subs[7]["ready"] and subs[7]["adapter"] == "morph-kgc-2.11" and subs[7]["preview"]
    assert not subs[8]["ready"] and any("accepted" in p for p in subs[8]["problems"])
    assert any("adapter" in p for p in subs[8]["problems"])
    assert not subs[9]["ready"] and any("not found in the harness" in p for p in subs[9]["problems"])
    # the instructions are stored as text, never run
    assert subs[7]["install"] == "pip install morph-kgc==2.11.0"


def test_plan_file_groups():
    rows = Q.read_plan()
    g = Q.groups_with([dict(engine="new-engine", group="rml")])
    steps = {s["id"]: s for s in Q.steps_of(rows, g)}
    assert "morph-kgc" not in steps["R6"]["engines"].split() and "new-engine" in steps["R6"]["engines"].split()
    assert steps["R0a"]["engines"] == "sg-java pysparql-generate sparql-anything"
    assert "RUNS=3" in steps["R1"]["env"] and steps["R3"]["env"].endswith("TIMEOUT=3600")
    assert [s["id"] for s in Q.steps_of(rows, g, kind="control")] == ["K1", "K2"]
    assert [s["id"] for s in Q.steps_of(rows, g, engines={"sparql-anything"})] == ["R0a", "R0b", "R0c"]


CTX = dict(snapshot="s1", kgc_bench=dict(tag="v0.2.1", harness="h1"), plan="p1")
PINS = {e: "%s=1" % e for e in Q.GROUPS["rml"] + Q.GROUPS["own"]}
CONTROL = [dict(workload="gtfs", scale="1", engine="morph-kgc", status="ok", wall_median_s="10.0"),
           dict(workload="gtfs-france-cities", scale="3", engine="morph-kgc", status="ok", wall_median_s="20.0")]


def previous_record():
    return dict(campaign="2026-Q4", status="finished", mode="full", context=dict(CTX, machine=Q.machine_facts()), pins=dict(PINS))


def test_plan_same_context_runs_only_the_new_pairs():
    pins = dict(PINS, flexrml="flexrml=2")
    plan = Q.make_plan("2027-Q1", CTX, pins, "2026-Q4", previous_record(), CONTROL, Q.read_plan(), Q.groups_with([]))
    assert plan["mode"] == "incremental" and plan["reasons"] == []
    assert plan["engines_new"] == ["flexrml"]
    assert {e for s in plan["steps_incremental"] for e in s["engines"].split()} == {"flexrml"}
    assert "R6" not in [s["id"] for s in plan["steps_incremental"]]          # FlexRML does not read RML-LV
    assert len(plan["steps_full"]) == len([r for r in Q.read_plan() if r["kind"] == "run"])
    assert plan["control"]["previous"]["gtfs@1@morph-kgc"] == ("ok", 10.0)


@pytest.mark.parametrize("change,reason", [
    (dict(snapshot="s2"), "data snapshot"), (dict(kgc_bench=dict(tag="v0.3.0", harness="h2")), "harness of kgc-bench"),
    (dict(plan="p2"), "campaign plan")])
def test_plan_context_changed_runs_everything(change, reason):
    plan = Q.make_plan("2027-Q1", dict(CTX, **change), PINS, "2026-Q4", previous_record(), CONTROL, Q.read_plan(), Q.groups_with([]))
    assert plan["mode"] == "full" and any(reason in r for r in plan["reasons"])


def test_plan_new_tag_same_harness_is_incremental():
    ctx = dict(CTX, kgc_bench=dict(tag="v0.2.2", harness="h1"))     # a new pin, the same harness
    plan = Q.make_plan("2027-Q1", ctx, PINS, "2026-Q4", previous_record(), CONTROL, Q.read_plan(), Q.groups_with([]))
    assert plan["mode"] == "incremental" and plan["engines_new"] == []


def test_plan_without_previous_campaign_is_full():
    plan = Q.make_plan("2027-Q1", CTX, PINS, None, None, [], Q.read_plan(), Q.groups_with([]))
    assert plan["mode"] == "full" and "no earlier quarterly campaign" in plan["reasons"][0]


def test_drift_of_the_control_set():
    plan = Q.make_plan("2027-Q1", CTX, PINS, "2026-Q4", previous_record(), CONTROL, Q.read_plan(), Q.groups_with([]))
    near = [dict(r, wall_median_s=str(float(r["wall_median_s"]) * 1.05)) for r in CONTROL]
    far = [dict(CONTROL[0], wall_median_s="12.5"), CONTROL[1]]
    assert Q.drift(plan, near) == []
    why = Q.drift(plan, far)
    assert len(why) == 1 and "+25 %" in why[0]
    assert Q.drift(plan, [dict(CONTROL[0], status="DNF"), CONTROL[1]])
    moved = Q.make_plan("2027-Q1", CTX, dict(PINS, **{"morph-kgc": "morph-kgc=2"}), "2026-Q4", previous_record(), CONTROL,
                        Q.read_plan(), Q.groups_with([]))
    assert "not comparable" in Q.drift(moved, near)[0]


def test_same_machine():
    m = Q.machine_facts()
    assert Q.same_machine(m, dict(m, ram_gb=(m["ram_gb"] or 0) + 0.5)) == []
    assert Q.same_machine(m, dict(m, cpu="another CPU"))[0].startswith("machine: cpu")


def write_csv(path, rows):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    cols = []
    for r in rows:
        cols += [k for k in r if k not in cols]
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)


def perf(w, s, e, v, t, date):
    return dict(workload=w, scale=s, engine=e, version=v, status="ok", runs="3", wall_s=t, wall_median_s=t, rss_mb="900",
                mem_cap="24G", triples="1000", equivalent="reference" if e == "morph-kgc" else "yes", note="", date=date,
                campaign="", digest="", time_limit_s="600")


def test_two_campaigns_merged_view(tmp_path):
    """Same context, one new version: only the new pair is planned, the earlier rows are carried
    forward, and the view of the new quarter has the latest measurement of each pair."""
    res = tmp_path / "repo" / "results"
    (tmp_path / "repo" / "snapshot").mkdir(parents=True)
    for f in ("scales.csv", "stats.csv", "facts.json"):
        (tmp_path / "repo" / "snapshot" / f).write_bytes(open(os.path.join(ROOT, "snapshot", f), "rb").read())
    write_csv(str(res / "2026-Q4" / "perf.csv"), [
        perf("gtfs-france-cities", "1", "morph-kgc", "2.10.0", "5.0", "2026-12-02T10:00:00"),
        perf("gtfs-france-cities", "1", "flexrml", "3.1.0", "1.0", "2026-12-02T11:00:00"),
        perf("gtfs-france-cities", "2", "flexrml", "3.1.0", "2.0", "2026-12-02T11:05:00")])
    write_csv(str(res / "2026-Q4" / "control" / "perf.csv"), CONTROL)
    Q.write_json(str(res / "2026-Q4" / "campaign.json"), previous_record())
    prev, rec = Q.previous_campaign("2027-Q1", results=str(res))
    assert prev == "2026-Q4"
    plan = Q.make_plan("2027-Q1", CTX, dict(PINS, flexrml="flexrml=2"), prev, rec,
                       Q.read_csv(str(res / prev / "control" / "perf.csv")), Q.read_plan(), Q.groups_with([]))
    assert plan["mode"] == "incremental" and plan["engines_new"] == ["flexrml"]
    # the server measured the new version of FlexRML on cities 1 only
    write_csv(str(res / "2027-Q1" / "perf.csv"), [perf("gtfs-france-cities", "1", "flexrml", "3.2.0", "0.8", "2027-03-03T10:00:00")])
    Q.write_json(str(res / "2027-Q1" / "campaign.json"), dict(campaign="2027-Q1", previous=prev, mode="incremental",
                                                              status="finished", context=CTX, pins=plan["pins"]))
    assert Q.write_carried(str(res), "2027-Q1", prev) == 3
    carried = Q.read_csv(str(res / "2027-Q1" / "carried.csv"))
    assert {r["measured_in"] for r in carried} == {"2026-Q4"}
    data = M.load(str(tmp_path / "repo"))
    view = {(r["scale"], r["engine"]): r for r in M.default_view(data["rows"], "2027-Q1")}
    assert view[("1", "flexrml")]["vlabel"] == "3.2.0" and not view[("1", "flexrml")]["carried"]
    assert view[("2", "flexrml")]["vlabel"] == "3.1.0" and view[("2", "flexrml")]["measured_in"] == "2026-Q4"
    assert view[("1", "morph-kgc")]["carried"] and view[("1", "morph-kgc")]["measured_in"] == "2026-Q4"
    allq1 = [r for r in data["rows"] if r["campaign"] == "2027-Q1"]
    assert len(allq1) == 4            # both versions of FlexRML on cities 1 stay in the data


def test_current_quarter():
    import datetime
    d = datetime.date
    assert Q.current_quarter(d(2027, 2, 28)) == "2026-Q4"
    assert Q.current_quarter(d(2027, 3, 1)) == "2026-Q4"      # two cut-off dates a year
    assert Q.current_quarter(d(2027, 5, 31)) == "2026-Q4"
    assert Q.current_quarter(d(2027, 6, 1)) == "2027-Q2"
    assert Q.current_quarter(d(2027, 11, 30)) == "2027-Q2"
    assert Q.current_quarter(d(2027, 12, 15)) == "2027-Q4"


@pytest.fixture
def no_network(monkeypatch):
    """Any command but a local git read fails the test."""
    real = subprocess.run

    def guard(argv, *a, **kw):
        if isinstance(argv, list) and argv[:2] == ["git", "-C"] and argv[3] in ("ls-files", "rev-parse", "show", "grep"):
            return real(argv, *a, **kw)
        raise AssertionError("command run during a dry run: %r" % (argv,))
    monkeypatch.setattr(Q.subprocess, "run", guard)


def test_launch_dry_run(tmp_path, monkeypatch, no_network, capsys):
    res = tmp_path / "results"
    Q.write_json(str(res / "2027-Q1" / "plan.json"), dict(campaign="2027-Q1", context=CTX))
    monkeypatch.setattr(Q, "RESULTS", str(res))
    monkeypatch.setenv("KGC_BENCH_SERVER", "test-server")
    run = Q.Runner(dry_run=True)
    Q.launch("2027-Q1", run)
    out = capsys.readouterr().out
    assert run.log[0] == Q.BELL                                        # the bell before the connection
    assert run.log[1].startswith("ssh ") and "ControlMaster=yes" in run.log[1] and "test-server" in run.log[1]
    assert run.log[2].startswith("rsync ") and "test-server:gtfs-france/" in run.log[2]
    assert "systemd-run --user --unit=gtfs-france-2027-q1" in run.log[3]
    assert "-O exit" in run.log[4]
    assert len(run.log) == 5 and out.count("[dry-run]") == 5


def test_status_and_fetch_dry_run(tmp_path, monkeypatch, no_network, capsys):
    monkeypatch.setattr(Q, "RESULTS", str(tmp_path / "results"))
    run = Q.Runner(dry_run=True)
    Q.status("2027-Q1", run)
    Q.fetch("2027-Q1", run)
    assert sum(c.startswith("ssh -o ControlMaster=yes") for c in run.log) == 2      # one connection per step
    assert any(c.startswith("rsync ") and "--include '*.csv'" in c for c in run.log)


def test_publish_dry_run(tmp_path, monkeypatch, no_network, capsys):
    res = tmp_path / "results"
    Q.write_json(str(res / "2027-Q1" / "plan.json"), dict(campaign="2027-Q1", submissions=[dict(issue=7, engine="Morph-KGC", version="2.11.0", adapter="morph-kgc")]))
    subs = tmp_path / "submissions.json"
    subs.write_text(json.dumps([dict(issue=7, preview=True, adapter="morph-kgc")]))
    monkeypatch.setattr(Q, "RESULTS", str(res))
    monkeypatch.setattr(Q, "SUBMISSIONS", str(subs))
    run = Q.Runner(dry_run=True)
    Q.publish("2027-Q1", run)
    cmds = run.log
    assert any("-m pytest" in c for c in cmds) and any("build_site.py" in c for c in cmds)
    assert any(c.startswith("git -C") and " commit " in c for c in cmds) and any(c.endswith(" push") for c in cmds)
    assert any(c.startswith("gh issue comment 7") for c in cmds) and any(c.startswith("gh issue close 7") for c in cmds)
    run2 = Q.Runner(dry_run=True)
    Q.publish("2027-Q1", run2, preview=True)
    assert not any("push" in c or "commit" in c for c in run2.log)
    assert any("results-preview" in c for c in run2.log)


def test_campaign_sh_with_a_stub(tmp_path):
    """scripts/campaign.sh on the server side, with a stub in place of the harness: the machine,
    the control set, the steps of the decided mode, campaign.json finished; a rerun runs nothing."""
    repo = tmp_path / "repo"
    (repo / "scripts").mkdir(parents=True)
    for f in ("quarterly.py", "campaign.sh"):
        (repo / "scripts" / f).write_bytes(open(os.path.join(ROOT, "scripts", f), "rb").read())
    calls = tmp_path / "calls.txt"
    stub = repo / "scripts" / "stub.sh"
    stub.write_text('echo "$KGC_BENCH_RESULTS|$1|$2|$3|$RUNS" >> %s\n' % calls)
    rec = previous_record()
    plan = Q.make_plan("2027-Q1", CTX, dict(PINS, flexrml="flexrml=2"), "2026-Q4", rec, CONTROL, Q.read_plan(), Q.groups_with([]))
    plan["previous_machine"] = rec["context"]["machine"]
    Q.write_json(str(repo / "results" / "2027-Q1" / "plan.json"), plan)
    env = dict(os.environ, RUNS_SH="scripts/stub.sh")
    subprocess.run(["sh", "scripts/campaign.sh", "results/2027-Q1/plan.json"], cwd=str(repo), env=env, check=True,
                   stdout=subprocess.DEVNULL)
    out = json.load(open(repo / "results" / "2027-Q1" / "campaign.json"))
    lines = calls.read_text().splitlines()
    assert out["status"] == "finished"
    # the stub wrote no control rows: the control set is not comparable, so a full run
    assert out["mode"] == "full" and any("control" in r for r in out["reasons"])
    assert sum("/control|" in ln for ln in lines) == 2 and lines[0].endswith("|5")
    assert len(lines) == 2 + len(plan["steps_full"])
    subprocess.run(["sh", "scripts/campaign.sh", "results/2027-Q1/plan.json"], cwd=str(repo), env=env, check=True,
                   stdout=subprocess.DEVNULL)
    assert len(calls.read_text().splitlines()) == len(lines)            # safe to rerun
