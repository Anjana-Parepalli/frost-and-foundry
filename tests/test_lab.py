"""Engine Laboratory: numbers come from the saved result files, and only those files are served."""

import json
import warnings

warnings.filterwarnings("ignore", category=DeprecationWarning)

from fastapi.testclient import TestClient  # noqa: E402

from api.app import app  # noqa: E402
from api.lab import EVIDENCE, RESULTS, WITH_TECH  # noqa: E402

client = TestClient(app)


def test_lab_numbers_are_read_from_the_result_files():
    lab = client.get("/api/lab").json()
    raw = json.loads((RESULTS / lab["factory_cap"]["source"]["file"]).read_text())
    for row in lab["factory_cap"]["rows"]:
        assert row["branching_mean"] == raw["runs"][str(row["cap"])]["summary"]["branching_mean"]
    assert [r["cap"] for r in lab["factory_cap"]["rows"]] == [1, 2, 3, None]
    assert len(lab["search_budget"]["rows"]) == 20
    assert all(r["before_ms"] > 0 and r["after_ms"] > 0 for r in lab["transitions"]["rows"])
    eras = {m["era"] for m in lab["matches"]}
    assert WITH_TECH in eras and len(eras) == 2  # historical and technology-enabled runs are labelled


def test_every_listed_evidence_file_exists_and_is_served():
    for name in EVIDENCE:
        assert (RESULTS / name).is_file(), name
    lab = client.get("/api/lab").json()
    r = client.get(f"/api/lab/evidence/{lab['factory_cap']['source']['file']}")
    assert r.status_code == 200 and r.json()["experiment"] == "factory_cap_random_policy"


def test_evidence_endpoint_serves_only_listed_files():
    for name in ("..%2F..%2FREADME.md", "README.md", "..%2Fapi%2Fapp.py", "unknown.json"):
        assert client.get(f"/api/lab/evidence/{name}").status_code == 404


def test_milestone_6_sections_are_computed_from_the_result_files():
    from benchmarks.compare import compare

    lab = client.get("/api/lab").json()
    coal = lab["coal"]["rows"]
    assert {r["stage"] for r in coal} == {"screen", "held-out"}
    baseline = next(r for r in coal if r["variant"] == "baseline" and r["agents"] == ["greedy", "greedy"])
    raw = json.loads((RESULTS / baseline["source"]["file"]).read_text())
    assert baseline["games"] == len(raw["games"])
    assert baseline["frozen_kings"] == sum(g["players"][c]["frozen"] for g in raw["games"] for c in ("WHITE", "BLACK"))
    runs = lab["engine"]["runs"]
    assert runs and all(r["source"]["file"] in EVIDENCE for r in runs)
    first = runs[0]
    assert first["score_rate"] == compare(RESULTS / first["source"]["file"])["score_rate"]
    assert first["wins"] + first["losses"] + first["draws"] == first["games"]
    depth = lab["engine"]["difficulty_depth"]
    assert [r["preset"] for r in depth["rows"]] == ["recruit", "commander", "general", "marshal"]


def test_winter_economy_section_reads_the_e11_files():
    lab = client.get("/api/lab").json()
    rows = lab["winter"]["rows"]
    assert len(rows) == 14 and {r["stage"] for r in rows} == {"screen", "held-out"}
    assert all(r["source"]["file"] in EVIDENCE and r["reconciliation_failures"] == 0 for r in rows)
    candidate = next(r for r in rows if r["variant"] == "m7-candidate" and r["stage"] == "screen"
                     and r["agents"][0] == "greedy-winter")
    assert candidate["distinct_games"] == 20
    assert candidate["targets"]["frozen_at_most_20pct_games"] is False
