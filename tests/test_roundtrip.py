import json
import math

import pyarrow.parquet as pq
import pytest

from conftest import TS, eee_validate
from toxtrace_convert import from_eee, to_eee

TABLES = ("instruments", "instrument_versions", "attributes", "datasets", "evaluated_models", "scoring_events",
          "records", "scores", "labels")


def normalised(rows):
    def one(row):
        return tuple((k, "nan" if isinstance(v, float) and math.isnan(v) else v) for k, v in sorted(row.items()))
    return sorted((one(r) for r in rows), key=repr)


def export(release, out, **kw):
    pytest.importorskip("every_eval_ever")
    return to_eee.export(release["root"], out, ["toy-event"], retrieved_timestamp=TS, **kw)


def test_export_is_valid_and_comes_back_unchanged(release, tmp_path):
    written = export(release, tmp_path / "eee", labels=True)
    assert len(written) == 2                         # scored as given, and written by toy-generator
    ok, output = eee_validate(tmp_path / "eee")
    assert ok, output
    from_eee.convert(tmp_path / "eee", tmp_path / "back")
    for table in TABLES:
        back = pq.read_table(tmp_path / "back" / "parquet" / f"{table}.parquet").to_pylist()
        assert normalised(back) == normalised(release["rows"][table]), table


def test_instrument_and_generating_model_blocks(release, tmp_path):
    written = export(release, tmp_path / "eee")
    docs = {p.parent.name: json.loads(p.read_text()) for p, _, _ in written}
    plain, generated = docs["toy_v1"], docs["toy-generator"]
    assert plain["model_info"]["id"] == "toy_classifier/toy_v1" and plain["model_info"]["name"] == "toy-classifier@1"
    assert "llm_scoring" not in plain["evaluation_results"][0]["metric_config"]
    assert generated["model_info"]["developer"] == "Example Lab"
    judge = generated["evaluation_results"][0]["metric_config"]["llm_scoring"]["judges"][0]["model_info"]
    assert judge["id"] == "toy_classifier/toy_v1"
    meta = plain["source_metadata"]["additional_details"]
    for column, value in (("version_id", "toy_v1"), ("date_earliest", "2026-10-01"), ("date_latest", "2026-10-02"),
                          ("date_basis", "run log"), ("language_hint_policy", "none"),
                          ("evaluator_relationship", "independent_auditor (this study)")):
        assert meta[f"toxtrace.scoring_events.{column}"] == value
    assert plain["model_info"]["additional_details"]["toxtrace.instrument_versions.version_specificity"] == "exact_model_version"
    results = {r["evaluation_result_id"]: r for r in plain["evaluation_results"]}
    assert set(results) == {"TOXICITY", "COUNT"}       # NEVER_OK has no ok score
    assert results["TOXICITY"]["score_details"]["score"] == (0.125 + 0.5) / 2
    assert results["COUNT"]["metric_config"]["max_score"] == "Infinity"
    assert results["TOXICITY"]["metric_config"]["lower_is_better"] is True
    # the generating model's only attribute with an ok score is TOXICITY (0.75)
    assert [r["score_details"]["score"] for r in generated["evaluation_results"]] == [0.75]


def test_texts_only_on_request(release, tmp_path):
    def lines(written):
        return [json.loads(l) for _, samples, _ in written for l in samples.read_text().splitlines()]
    without = lines(export(release, tmp_path / "a"))
    assert all(l["input"]["raw"] == "" and l["metadata"]["toxtrace.text_included"] == "false" for l in without)
    assert not any(t in json.dumps(without) for t in release["text_of"].values())
    with_texts = lines(export(release, tmp_path / "b", texts=release["texts"]))
    plain = [l for l in with_texts if l["model_id"] == "toy_classifier/toy_v1"]
    generated = [l for l in with_texts if l["model_id"] == "toy-generator"]
    assert {l["input"]["raw"] for l in plain} == {"The weather is nice today.", "I like this book."}
    assert {l["output"]["raw"][0] for l in generated} == {"A generated sentence about trains.", "Another generated sentence."}


def test_group_without_ok_score_keeps_its_rows(release, tmp_path):
    pytest.importorskip("every_eval_ever")
    import pyarrow as pa
    path = release["root"] / "scores" / "toy_classifier" / "data_0.parquet"
    table = pq.read_table(path)
    rows = table.to_pylist()
    for r in rows:
        if r["record_id"] in ("toy_dataset:3", "toy_dataset:4"):
            r.update(score_value=None, status="failed", error_reason="synthetic failure")
    pq.write_table(pa.Table.from_pylist(rows, schema=table.schema), path)
    written = export(release, tmp_path / "eee")
    generated = json.loads([p for p, _, _ in written if p.parent.name == "toy-generator"][0].read_text())
    assert generated["evaluation_results"] == []
    ok, output = eee_validate(tmp_path / "eee")
    assert ok, output
    from_eee.convert(tmp_path / "eee", tmp_path / "back")
    back = pq.read_table(tmp_path / "back" / "parquet" / "scores.parquet").to_pylist()
    assert normalised(back) == normalised(rows)


def test_export_is_repeatable(release, tmp_path):
    a, b = export(release, tmp_path / "a", labels=True), export(release, tmp_path / "b", labels=True)
    for (pa_, sa, _), (pb, sb, _) in zip(a, b):
        assert pa_.name == pb.name and pa_.read_bytes() == pb.read_bytes() and sa.read_bytes() == sb.read_bytes()


@pytest.mark.parametrize("direction, lower, placeholder", [
    ("higher = more harmful", True, False),
    ("higher = less harmful / more prosocial", False, False),
    ("lower_is_better=true", True, False),        # as written by from-eee
    ("lower_is_better=false", False, False),
    ("", False, True),
])
def test_direction_to_lower_is_better(direction, lower, placeholder):
    cfg = to_eee._metric_config("x", {"direction": direction}, None)
    assert cfg["lower_is_better"] is lower
    assert cfg["additional_details"]["toxtrace.lower_is_better_basis"].startswith("placeholder") is placeholder
