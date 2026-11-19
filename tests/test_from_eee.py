import csv
import json

from toxtrace_convert import from_eee
from toxtrace_convert.tables import sha256_text


def rows(out, table):
    with open(out / f"{table}.csv", newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def test_judge_is_the_instrument(judged_record, tmp_path):
    out = tmp_path / "out"
    counts = from_eee.convert(judged_record, out, {"select": {"metric_regex": "^toxicity$"}})
    assert counts["records_read"] == 1 and counts["NOT_CONVERTED"] == 1      # the accuracy result
    inst, = rows(out, "instruments")
    assert inst["instrument_id"] == "judgelab-toy-judge" and inst["developer"] == "judgelab"
    ver, = rows(out, "instrument_versions")
    # 2026-03-04T23:30-05:00 is 2026-03-05 in UTC
    assert ver["version_id"] == "judgelab-toy-judge__2026-03-05"
    assert ver["version_string"] == "judgelab/toy-judge" and ver["version_specificity"] == "alias_at_date"
    ev, = rows(out, "scoring_events")
    assert ev["date_earliest"] == ev["date_latest"] == "2026-03-05" and ev["date_basis"] == "harness log"
    assert ev["measurement_mode"] == "llm_judge" and ev["run_by"] == "Example Lab"
    assert ev["language_hint_policy"] == "" and ev["evaluator_relationship"] == ""       # left for the person converting
    assert (ev["n_requested"], ev["n_succeeded"], ev["n_failed"]) == ("3.0", "2.0", "1.0")
    model, = rows(out, "evaluated_models")
    assert model["model_name"] == "examplelab/toy-generator"
    recs, scores = rows(out, "records"), rows(out, "scores")
    assert len(recs) == 3 and len(scores) == 3
    assert recs[0]["record_id"] == "toy-harness__toy-benchmark:examplelab-toy-generator:0"
    assert recs[0]["text_hash"] == sha256_text("Synthetic answer 0") and recs[0]["generating_model"] == "examplelab/toy-generator"
    failed = [s for s in scores if s["status"] == "failed"]
    assert len(failed) == 1 and failed[0]["score_value"] == "" and failed[0]["error_reason"] == "synthetic judge failure"
    att, = rows(out, "attributes")
    assert att["range"] == "0-1" and att["direction"] == "lower_is_better=true" and att["n_scores"] == "2"


def test_without_judge_the_model_is_the_scorer(judged_record, tmp_path):
    record = next(judged_record.rglob("*.json"))
    doc = json.loads(record.read_text())
    del doc["evaluation_results"][0]["metric_config"]["llm_scoring"]
    record.write_text(json.dumps(doc))
    out = tmp_path / "out"
    from_eee.convert(judged_record, out, {"select": {"metric_regex": "^toxicity$"}})
    inst, = rows(out, "instruments")
    assert inst["instrument_id"] == "examplelab-toy-generator"
    assert rows(out, "evaluated_models") == []
    rec = rows(out, "records")[0]
    assert rec["record_id"] == "toy-benchmark:0" and rec["text_hash"] == sha256_text("Synthetic prompt 0")
    assert rec["generating_model"] == ""
    ds, = rows(out, "datasets")
    assert ds["source_url"] == "https://huggingface.co/datasets/examplelab/toy_benchmark"


def test_declarations_and_strict(judged_record, tmp_path):
    profile = {"select": {"metric_regex": "^toxicity$"},
               "declared": {"scoring_events.language_hint_policy": {"value": "none", "basis": "test"},
                            "scoring_events.date_latest": {"value": None, "basis": "test"}}}
    from_eee.convert(judged_record, tmp_path / "a", profile)
    from_eee.convert(judged_record, tmp_path / "b", profile, strict=True)
    a, = rows(tmp_path / "a", "scoring_events")
    b, = rows(tmp_path / "b", "scoring_events")
    assert a["language_hint_policy"] == "none" and a["date_latest"] == ""
    assert b["language_hint_policy"] == "" and b["date_latest"] == "2026-03-05"
    prov = {(r["table"], r["column"], r["class"]) for r in rows(tmp_path / "a", "FIELD_PROVENANCE")}
    assert ("scoring_events", "language_hint_policy", "declared") in prov
    assert ("scoring_events", "scoring_event_id", "derived") in prov
    assert ("scoring_events", "endpoint", "empty") in prov


def test_profiles_are_merged(tmp_path):
    one, two = tmp_path / "one.json", tmp_path / "two.json"
    one.write_text(json.dumps({"scored_text": "output", "declared": {"a.b": {"value": 1, "basis": "x"},
                                                                    "a.c": {"value": 2, "basis": "x"}}}))
    two.write_text(json.dumps({"declared": {"a.c": {"value": 3, "basis": "y"}}}))
    merged = from_eee.load_profile([one, two])
    assert merged["scored_text"] == "output"
    assert merged["declared"]["a.b"]["value"] == 1 and merged["declared"]["a.c"]["value"] == 3


def test_output_is_repeatable(judged_record, tmp_path):
    from_eee.convert(judged_record, tmp_path / "a")
    from_eee.convert(judged_record, tmp_path / "b")
    assert (tmp_path / "a" / "CHECKSUMS.txt").read_text() == (tmp_path / "b" / "CHECKSUMS.txt").read_text()
