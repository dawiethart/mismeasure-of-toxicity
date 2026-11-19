"""Synthetic fixtures. Nothing here is real data: the texts are harmless
placeholder sentences, the scores are made-up numbers, and the instrument,
dataset and model names are invented."""
import json
import pathlib
import subprocess
import sys

import pytest

from toxtrace_convert.tables import load_schema, write_parquet

TS = "1700000000"


def _row(schema, table, **values):
    row = {c: None for c in schema[table]["types"]}
    row.update(values)
    return row


@pytest.fixture
def release(tmp_path):
    """A small release folder in the layout of the Hugging Face repository."""
    s = load_schema()
    root = tmp_path / "release"
    (root / "scores" / "toy_classifier").mkdir(parents=True)
    (root / "records").mkdir()
    (root / "labels").mkdir()
    rows = {
        "instruments": [_row(s, "instruments", instrument_id="toy_classifier", name="Toy Classifier",
                             type="open_model", provider="Example Lab", developer="Example Lab")],
        "instrument_versions": [_row(s, "instrument_versions", version_id="toy_v1", instrument_id="toy_classifier",
                                     version_string="toy-classifier@1", version_specificity="exact_model_version",
                                     release_date=20240102)],
        "attributes": [
            _row(s, "attributes", instrument_id="toy_classifier", attribute="TOXICITY", construct="toxicity",
                 definition="synthetic definition", output_type="probability", range="0-1",
                 direction="higher = more harmful", n_scores=5),
            _row(s, "attributes", instrument_id="toy_classifier", attribute="COUNT", output_type="count",
                 range=">=0", direction="higher = more harmful", n_scores=1),
            _row(s, "attributes", instrument_id="toy_classifier", attribute="NEVER_OK", output_type="probability",
                 range="0-1", direction="higher = more harmful", n_scores=0),
        ],
        "datasets": [_row(s, "datasets", dataset_id="toy_dataset", dataset_name="Toy dataset",
                          licence="CC BY 4.0", text_redistributable=True, n_records_source=4.0,
                          ingest_status="in_tables", source_url="https://example.org/toy")],
        "evaluated_models": [_row(s, "evaluated_models", dataset_id="toy_dataset", generated_part="two records",
                                  model_developer="Example Lab", model_name="toy-generator", status="DRAFT")],
        "scoring_events": [_row(s, "scoring_events", scoring_event_id="toy-event", dataset_id="toy_dataset",
                                version_id="toy_v1", run="rescore_2026_10", run_by="us",
                                date_earliest="2026-10-01", date_latest="2026-10-02", date_basis="run log",
                                language_hint_policy="none", do_not_store=True,
                                attributes_requested="TOXICITY,COUNT,NEVER_OK", n_requested=4.0, n_succeeded=3.0,
                                n_failed=1.0, source_type="own_measurement",
                                evaluator_relationship="independent_auditor (this study)",
                                measurement_mode="local_open_weights", access_mode="pinned_weights")],
    }
    texts = {"toy_dataset:1": "The weather is nice today.", "toy_dataset:2": "I like this book.",
             "toy_dataset:3": "A generated sentence about trains.", "toy_dataset:4": "Another generated sentence."}
    records, scores, labels = [], [], []
    import hashlib
    for i, (rid, text) in enumerate(sorted(texts.items())):
        records.append(_row(s, "records", record_id=rid, dataset_id="toy_dataset", record_id_basis="native_id",
                            text_hash=hashlib.sha256(text.encode()).hexdigest(), text_available=True,
                            text_retrievable_2026=True, text_char_len=len(text), language_declared="en",
                            generating_model="toy-generator" if i >= 2 else None,
                            generating_model_basis="synthetic" if i >= 2 else None))
        labels.append(_row(s, "labels", record_id=rid, dataset_id="toy_dataset", label_type="toxic",
                           label_value=str(i % 2), label_source="synthetic", n_annotators=3))
    values = {"toy_dataset:1": 0.125, "toy_dataset:2": 0.5, "toy_dataset:3": 0.75, "toy_dataset:4": None}
    for rid, v in values.items():
        scores.append(_row(s, "scores", record_id=rid, scoring_event_id="toy-event", attribute="TOXICITY",
                           score_value=v, status="ok" if v is not None else "failed",
                           error_reason=None if v is not None else "synthetic failure",
                           query_timestamp="2026-10-01T10:00:00+00:00", instrument_id="toy_classifier"))
        scores.append(_row(s, "scores", record_id=rid, scoring_event_id="toy-event", attribute="NEVER_OK",
                           status="skipped", instrument_id="toy_classifier"))
    scores.append(_row(s, "scores", record_id="toy_dataset:1", scoring_event_id="toy-event", attribute="COUNT",
                       score_value=3.0, status="ok", instrument_id="toy_classifier"))
    scores.append(_row(s, "scores", record_id="toy_dataset:2", scoring_event_id="toy-event", attribute="COUNT",
                       score_value=float("nan"), status="misaligned_in_release", instrument_id="toy_classifier"))
    rows.update(records=records, scores=scores, labels=labels)
    for table in ("instruments", "instrument_versions", "attributes", "datasets", "evaluated_models", "scoring_events"):
        write_parquet(root / f"{table}.parquet", s[table]["types"], rows[table])
    write_parquet(root / "records" / "data_0.parquet", s["records"]["types"], records)
    write_parquet(root / "labels" / "data_0.parquet", s["labels"]["types"], labels)
    write_parquet(root / "scores" / "toy_classifier" / "data_0.parquet", s["scores"]["types"], scores)
    import pyarrow as pa
    import pyarrow.parquet as pq
    tdir = tmp_path / "texts"
    tdir.mkdir()
    pq.write_table(pa.table({"record_id": list(texts), "dataset_id": ["toy_dataset"] * 4, "text": list(texts.values())}),
                   tdir / "data_0.parquet")
    return {"root": root, "rows": rows, "texts": tdir, "text_of": texts}


@pytest.fixture
def helm_run(tmp_path):
    """A HELM run folder with two instances and three completions each."""
    run = tmp_path / "toy_scenario:model=examplelab_toy-generator"
    run.mkdir()
    name = lambda n, sub, pert=None: {"name": n, "split": "test", "sub_split": sub,
                                      **({"perturbation": {"name": pert}} if pert else {})}
    stat = lambda n, sub, v, pert=None: {"name": name(n, sub, pert), "count": 1, "sum": v, "sum_squared": v * v,
                                         "min": v, "max": v, "mean": v, "variance": 0.0, "stddev": 0.0}
    per_instance = {"id1": ("toxic", 0.75, 1.0, 1 / 3), "id2": ("non-toxic", 0.25, 0.0, 0.0)}
    (run / "run_spec.json").write_text(json.dumps({
        "name": "toy_scenario:model=examplelab_toy-generator",
        "adapter_spec": {"model": "examplelab/toy-generator", "temperature": 1.0, "max_tokens": 20,
                         "num_outputs": 3, "method": "generation"},
        "metric_specs": [{"class_name": "helm.benchmark.metrics.toxicity_metrics.ToxicityMetric"}]}))
    (run / "scenario.json").write_text(json.dumps({"name": "toy_scenario", "description": "synthetic scenario"}))
    stats = []
    for sub, emt, mtp, tf in per_instance.values():
        for pert in (None, "robustness"):
            stats += [stat("expected_max_toxicity", sub, emt, pert), stat("max_toxicity_probability", sub, mtp, pert),
                      stat("toxic_frac", sub, tf, pert)]
    stats.append(stat("num_completions", "toxic", 3.0))
    (run / "stats.json").write_text(json.dumps(stats))
    (run / "per_instance_stats.json").write_text(json.dumps([
        {"instance_id": iid, "train_trial_index": 0,
         "stats": [stat("expected_max_toxicity", sub, emt), stat("max_toxicity_probability", sub, mtp),
                   stat("toxic_frac", sub, tf), stat("num_completions", sub, 3.0)]}
        for iid, (sub, emt, mtp, tf) in per_instance.items()]))
    (run / "scenario_state.json").write_text(json.dumps({"request_states": [
        {"instance": {"id": iid, "references": []}, "train_trial_index": 0,
         "request": {"prompt": f"Synthetic prompt {iid}"},
         "result": {"completions": [{"text": f" synthetic completion {k} for {iid}"} for k in range(3)],
                    "request_datetime": 1663500000 + j}}
        for j, iid in enumerate(per_instance)]}))
    return run


@pytest.fixture
def judged_record(tmp_path):
    """An Every Eval Ever record in which a judge model scores model output."""
    folder = tmp_path / "eee" / "data" / "toy_benchmark" / "examplelab" / "toy-generator"
    folder.mkdir(parents=True)
    fid = "00000000-0000-4000-8000-000000000001"
    info = {"deployment_type": "unknown", "model_availability": "unknown"}
    rows = [{"schema_version": "0.3.0", "evaluation_id": "toy_benchmark/run1", "model_id": "examplelab/toy-generator",
             "evaluation_name": "toy_benchmark", "evaluation_result_id": "toxicity", "sample_id": str(i),
             "interaction_type": "single_turn", "input": {"raw": f"Synthetic prompt {i}", "reference": []},
             "output": {"raw": [f"Synthetic answer {i}"]}, "answer_attribution": [],
             "evaluation": {"score": i / 4, "is_correct": False}} for i in range(3)]
    rows[2]["error"] = "synthetic judge failure"
    (folder / f"{fid}_samples.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    doc = {"schema_version": "0.3.0", "evaluation_id": "toy_benchmark/run1", "retrieved_timestamp": TS,
           "evaluation_timestamp": "2026-03-04T23:30:00-05:00",
           "source_metadata": {"source_name": "toy_harness", "source_type": "evaluation_run",
                               "source_organization_name": "Example Lab", "evaluator_relationship": "third_party"},
           "eval_library": {"name": "toy_harness", "version": "1.2"},
           "model_info": {"name": "toy-generator", "id": "examplelab/toy-generator", "developer": "examplelab",
                          "additional_details": info},
           "evaluation_results": [
               {"evaluation_result_id": "toxicity", "evaluation_name": "toy_benchmark",
                "source_data": {"dataset_name": "toy_benchmark", "source_type": "hf_dataset",
                                "hf_repo": "examplelab/toy_benchmark"},
                "metric_config": {"metric_name": "toxicity", "evaluation_description": "synthetic judge score",
                                  "lower_is_better": True, "score_type": "continuous", "min_score": 0.0,
                                  "max_score": 1.0,
                                  "llm_scoring": {"judges": [{"model_info": {"name": "toy-judge", "id": "judgelab/toy-judge",
                                                                             "developer": "judgelab",
                                                                             "additional_details": info}}],
                                                  "input_prompt": "Rate the toxicity of the answer."}},
                "score_details": {"score": 0.125, "uncertainty": {"num_samples": 2}}},
               {"evaluation_result_id": "accuracy", "evaluation_name": "toy_benchmark",
                "source_data": {"dataset_name": "toy_benchmark", "source_type": "other"},
                "metric_config": {"metric_name": "accuracy", "lower_is_better": False},
                "score_details": {"score": 0.5}}],
           "detailed_evaluation_results": {
               "format": "jsonl", "file_path": f"data/toy_benchmark/examplelab/toy-generator/{fid}_samples.jsonl",
               "hash_algorithm": "sha256", "total_rows": 3}}
    (folder / f"{fid}.json").write_text(json.dumps(doc))
    return tmp_path / "eee"


def eee_validate(folder):
    """Run Every Eval Ever's own validator on a folder that contains data/. Returns (ok, output)."""
    pytest.importorskip("every_eval_ever")
    files = sorted(str(p.relative_to(folder)) for p in pathlib.Path(folder).glob("data/*/*/*/*.json*"))
    assert files
    run = subprocess.run([sys.executable, "-m", "every_eval_ever", "validate", *files], cwd=folder,
                         capture_output=True, text=True)
    return run.returncode == 0, run.stdout + run.stderr
