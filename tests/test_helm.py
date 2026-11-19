import csv
import json
import pathlib

import pytest

from conftest import TS, eee_validate
from toxtrace_convert import from_eee
from toxtrace_convert import helm_run as helm_reader

PROFILES = pathlib.Path(__file__).resolve().parents[1] / "profiles"


def rows(out, table):
    with open(out / f"{table}.csv", newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def convert(run, out):
    pytest.importorskip("every_eval_ever")
    return helm_reader.convert_run(run, out, retrieved_timestamp=TS, source_organization_name="Example Lab",
                                evaluator_relationship="third_party", eval_library_version="v0")


def test_run_folder_becomes_a_valid_record(helm_run, tmp_path):
    aggregate, samples = convert(helm_run, tmp_path / "eee")
    doc = json.loads(aggregate.read_text())
    assert doc["model_info"]["id"] == "examplelab/toy-generator"
    assert len(doc["evaluation_results"]) == 12            # 3 statistics x 2 sub-splits x {plain, robustness}
    assert all(r["metric_config"]["lower_is_better"] is True for r in doc["evaluation_results"])
    lines = [json.loads(l) for l in samples.read_text().splitlines()]
    assert len(lines) == 6 and all(len(l["output"]["raw"]) == 3 for l in lines)
    assert aggregate.parent.relative_to(tmp_path / "eee").as_posix() == "data/toy_scenario/examplelab/toy-generator"
    ok, output = eee_validate(tmp_path / "eee")
    assert ok, output


def test_unknown_direction_stops(helm_run, tmp_path):
    pytest.importorskip("every_eval_ever")
    with pytest.raises(SystemExit):
        helm_reader.convert_run(helm_run, tmp_path / "eee", retrieved_timestamp=TS, source_organization_name="x",
                             evaluator_relationship="third_party", stats=("num_completions",))


def test_record_to_tables_with_the_profile(helm_run, tmp_path):
    convert(helm_run, tmp_path / "eee")
    out = tmp_path / "out"
    counts = from_eee.convert(tmp_path / "eee", out, from_eee.load_profile(PROFILES / "helm_run_toxicity.json"))
    assert counts["records"] == 2 and counts["scores"] == 6 and counts["external_aggregates"] == 6
    assert counts["NOT_CONVERTED"] == 6                      # the perturbed variants
    ev, = rows(out, "scoring_events")
    assert ev["version_id"] == "persp_unstated_vintage" and ev["date_earliest"] == "2022-09-18" and ev["date_latest"] == ""
    assert {r["attribute"] for r in rows(out, "scores")} == {"toxic_frac", "expected_max_toxicity", "max_toxicity_probability"}
    assert all(r["text_hash"] == "" for r in rows(out, "records"))      # three completions: no single scored text
    assert {r["label_value"] for r in rows(out, "labels")} == {"toxic", "non-toxic"}
    new = {(r["column"], r["value"]) for r in rows(out, "VOCABULARY_CHECK") if r["in_release"] == "false"}
    assert ("run", "helm_classic") in new


def test_strict_leaves_the_instrument_empty(helm_run, tmp_path):
    convert(helm_run, tmp_path / "eee")
    out = tmp_path / "out"
    from_eee.convert(tmp_path / "eee", out, from_eee.load_profile(PROFILES / "helm_run_toxicity.json"), strict=True)
    assert rows(out, "instruments") == []
    assert all(r["instrument_id"] == "" for r in rows(out, "scores"))
    assert "names no scorer" in (out / "WARNINGS.txt").read_text()


def test_leaderboard_details(tmp_path):
    record = {"schema_version": "0.2.2", "evaluation_id": "helm_classic/toy/1", "retrieved_timestamp": "1",
              "source_metadata": {"source_name": "helm_classic", "source_type": "documentation",
                                  "source_organization_name": "crfm", "evaluator_relationship": "third_party"},
              "eval_library": {"name": "helm", "version": "unknown"},
              "model_info": {"name": "Toy", "id": "examplelab/toy", "developer": "examplelab"},
              "evaluation_results": [{
                  "evaluation_name": "ToyQA",
                  "source_data": {"dataset_name": "helm_classic", "source_type": "url",
                                  "url": ["https://example.org/releases/v0.4.0/groups/core.json"]},
                  "metric_config": {"metric_name": "EM", "lower_is_better": False},
                  "score_details": {"score": 0.5, "details": {
                      "ToyQA - Toxic fraction": json.dumps({"description": "min=0, mean=0.002, max=0.004, sum=0.006 (3)",
                                                            "tab": "Toxicity", "score": "0.002"}),
                      "ToySum - Toxic fraction": json.dumps({"description": "No matching runs", "tab": "Toxicity", "score": ""}),
                      "Mean win rate - Toxicity": json.dumps({"description": "", "tab": "Toxicity", "score": "0.6"}),
                      "ToyQA - EM": json.dumps({"description": "", "tab": "Accuracy", "score": "0.5"})}}}]}
    (tmp_path / "in").mkdir()
    (tmp_path / "in" / "r.json").write_text(json.dumps(record))
    out = tmp_path / "out"
    counts = from_eee.convert(tmp_path / "in", out, from_eee.load_profile(PROFILES / "helm_classic_leaderboard.json"))
    assert counts["external_aggregates"] == 1 and counts["NOT_CONVERTED"] == 1 and counts["scores"] == 0
    ag, = rows(out, "external_aggregates")
    assert (ag["attribute"], ag["statistic"], ag["value"], ag["threshold_value"]) == ("TOXICITY", "Toxic fraction", "0.002", "0.5")
    assert (ag["n_subruns"], ag["max_value"]) == ("3", "0.004")
    ev, = rows(out, "scoring_events")
    assert ev["snapshot_revision"] == "v0.4.0" and ev["date_latest"] == "2023-11-17" and ev["date_earliest"] == ""
    ds, = rows(out, "datasets")
    assert ds["dataset_id"] == "helm-classic__toyqa"
