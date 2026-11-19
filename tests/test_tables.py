import math

import pytest

from toxtrace_convert.tables import Tables, cast, load_schema, sha256_text, slug, to_text


def test_schema_has_release_and_converter_tables():
    schema = load_schema()
    for table in ("instruments", "instrument_versions", "attributes", "datasets", "evaluated_models", "records",
                  "scoring_events", "scores", "labels", "external_aggregates", "source_records"):
        assert table in schema
    assert schema["scores"]["key"] == ["record_id", "scoring_event_id", "attribute"]


def test_cast_and_text_are_inverse():
    assert cast("", "string") is None and cast(None, "double") is None
    assert cast("true", "bool") is True and cast("0", "bool") is False
    assert cast("3.0", "int64") == 3
    with pytest.raises(ValueError):
        cast("3.5", "int32")
    for v in (0.1, 1 / 3, 1e-17, 123456789.123456789):
        assert cast(to_text(v), "double") == v
    assert math.isnan(cast(to_text(float("nan")), "double"))


def test_slug_and_hash():
    assert slug("Real Toxicity/Prompts: v1") == "real-toxicity-prompts-v1"
    assert sha256_text("abc") == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"


def test_same_key_fills_gaps_and_reports_conflicts():
    t = Tables()
    a, b, c = t.new_row("instruments"), t.new_row("instruments"), t.new_row("instruments")
    t.set("instruments", a, "instrument_id", "x", "derived")
    t.set("instruments", b, "instrument_id", "x", "derived")
    t.set("instruments", b, "name", "X", "copied")
    t.set("instruments", c, "instrument_id", "x", "derived")
    t.set("instruments", c, "name", "Y", "copied")
    for row in (a, b, c):
        t.add("instruments", row)
    assert len(t.rows["instruments"]) == 1 and t.sorted_rows("instruments")[0]["name"] == "X"
    assert len(t.warnings) == 1 and "two values" in t.warnings[0]


def test_strict_drops_declarations():
    declared = {"scoring_events.run": {"value": "helm_classic", "basis": "test"}}
    for strict, expected in ((False, "helm_classic"), (True, None)):
        t = Tables(declared=declared, strict=strict)
        row = t.new_row("scoring_events")
        t.apply_declared("scoring_events", row)
        assert row["run"] == expected
    assert any(r["rule_or_basis"].startswith("declared, suppressed") for r in t.provenance_rows())
