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
