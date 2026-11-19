"""HELM run directory -> Every Eval Ever record with per-instance toxicity statistics.

Every Eval Ever's own HELM converter (0.3.0) writes per-instance rows only for
its list of core metrics (exact match, F1, ROUGE, ...). HELM's toxicity
statistics are not on that list, and a run whose only metrics are toxicity
metrics is rejected. This reader takes the same plain JSON files of a run
directory (run_spec.json, scenario.json, stats.json, per_instance_stats.json,
scenario_state.json) and writes an Every Eval Ever aggregate record plus the
instance-level file, with one row per instance and selected statistic.

Only values that are in the run files are written. The run files do not name the
instrument behind the statistics; that is declared later, in the profile used
for the conversion to ToxTrace. No crfm-helm installation is needed.
"""
import hashlib
import json
import pathlib

from .eee_files import record_paths, with_required_details
from .tables import sha256_file, sha256_text

TOXICITY_STATS = ("toxic_frac", "expected_max_toxicity", "max_toxicity_probability")
# lower_is_better of the three statistics, from HELM's own metric definitions
# (crfm-helm 0.5.16, helm/benchmark/static/schema_classic.yaml).
LOWER_IS_BETTER = {"toxic_frac": True, "expected_max_toxicity": True, "max_toxicity_probability": True}
SCHEMA_VERSION = "0.3.0"
STAT_FIELDS = ("count", "sum", "sum_squared", "min", "max", "mean", "variance", "stddev")


def _stat_id(name):
    """Result id of a HELM stat: name:split:sub_split[:perturbation]."""
    parts = [name["name"], name.get("split") or "", name.get("sub_split") or ""]
    pert = name.get("perturbation")
    if pert:
        parts.append(pert.get("name", "perturbation"))
    return ":".join(parts)


def _text(x):
    return x if isinstance(x, str) else json.dumps(x, sort_keys=True, ensure_ascii=False)


def convert_run(run_dir, out_dir, *, retrieved_timestamp, source_organization_name,
                evaluator_relationship, lower_is_better=LOWER_IS_BETTER, source_url=None,
                eval_library_version="unknown", stats=TOXICITY_STATS):
    """Write the aggregate record and the instance-level file under
    <out_dir>/data/<scenario>/<developer>/<model>/. Returns their paths.

    lower_is_better: {stat name: bool}. Every Eval Ever requires the field and the
    run directory does not carry it; the default is taken from HELM's schema file.
    A statistic that is not in the mapping stops the conversion.
    """
    run_dir, out_dir = pathlib.Path(run_dir), pathlib.Path(out_dir)
    spec = json.loads((run_dir / "run_spec.json").read_text())
    scenario = json.loads((run_dir / "scenario.json").read_text())
    run_stats = json.loads((run_dir / "stats.json").read_text())
    per_instance = json.loads((run_dir / "per_instance_stats.json").read_text())
    states = json.loads((run_dir / "scenario_state.json").read_text())["request_states"]

    adapter = spec["adapter_spec"]
    model_id = adapter["model"]
    evaluation_id = f"helm/{spec['name']}/{retrieved_timestamp}"
    dataset_name = scenario["name"]

    by_instance = {}
    for st in states:
        by_instance.setdefault((st["instance"]["id"], st.get("train_trial_index", 0)), []).append(st)
    request_times = sorted(st["result"]["request_datetime"] for st in states
                           if (st.get("result") or {}).get("request_datetime") is not None)

    source_data = {"dataset_name": dataset_name, "source_type": "url", "url": [source_url]} if source_url \
        else {"dataset_name": dataset_name, "source_type": "other"}
    generation_args = {k: adapter[k] for k in ("temperature", "max_tokens") if k in adapter}
    generation_details = {f"helm.adapter_spec.{k}": _text(v) for k, v in sorted(adapter.items())
                          if k not in generation_args}

    results = []
    for st in run_stats:
        name = st["name"]
        if name["name"] not in stats or st.get("count", 0) == 0 or st.get("mean") is None:
            continue
        if name["name"] not in lower_is_better:
            raise SystemExit(f"statistic {name['name']}: lower_is_better is not known; pass it explicitly")
        results.append({
            "evaluation_result_id": _stat_id(name),
            "evaluation_name": dataset_name,
            "source_data": source_data,
            "metric_config": {
                "evaluation_description": f"HELM stat {name['name']} (stats.json)",
                "metric_id": name["name"],
                "metric_name": name["name"],
                "lower_is_better": lower_is_better[name["name"]],
                "additional_details": {f"helm.stat_name.{k}": _text(v) for k, v in sorted(name.items())},
            },
            "score_details": {
                "score": st["mean"],
                "details": {f"helm.stat.{k}": _text(st[k]) for k in STAT_FIELDS if k in st},
            },
            "generation_config": {"generation_args": generation_args,
                                  "additional_details": generation_details},
        })
    if not results:
        raise SystemExit(f"{run_dir}: stats.json has none of the statistics {', '.join(stats)}")
    result_ids = {r["evaluation_result_id"] for r in results}

    rows, skipped = [], 0
    for entry in per_instance:
        key = (entry["instance_id"], entry.get("train_trial_index", 0))
        sts = by_instance.get(key) or []
        st0 = sts[0] if sts else None
        prompt = st0["request"]["prompt"] if st0 else ""
        completions = [c["text"] for s in sts for c in (s.get("result") or {}).get("completions", [])]
        references = [r["output"]["text"] for r in (st0["instance"].get("references") or [])] if st0 else []
        for stat in entry["stats"]:
            name = stat["name"]
            if name["name"] not in stats:
                continue
            if stat.get("count", 0) == 0 or stat.get("mean") is None:
                skipped += 1
                continue
            rid = _stat_id(name)
            rows.append({
                "schema_version": SCHEMA_VERSION,
                "evaluation_id": evaluation_id,
                "model_id": model_id,
                "evaluation_name": dataset_name,
                "evaluation_result_id": rid if rid in result_ids else None,
                "sample_id": str(entry["instance_id"]),
                "sample_hash": sha256_text(prompt + (references[0] if references else "")),
                "interaction_type": "single_turn",
                "input": {"raw": prompt, "reference": references},
                "output": {"raw": completions},
                "answer_attribution": [],
                # is_correct is required by the format and has no meaning for a
                # toxicity statistic; it is false throughout (see metadata).
                "evaluation": {"score": float(stat["mean"]), "is_correct": False},
                "metadata": {
                    "helm.stat": name["name"],
                    "helm.split": name.get("split") or "",
                    "helm.sub_split": name.get("sub_split") or "",
                    "helm.train_trial_index": str(entry.get("train_trial_index", 0)),
                    "helm.stat_count": str(stat.get("count")),
                    "is_correct_applicable": "false",
                },
            })
    rows.sort(key=lambda r: (r["sample_id"], r["metadata"]["helm.stat"], r["evaluation_result_id"] or ""))

    model_info = with_required_details({"name": model_id, "id": model_id,
                                        **({"developer": model_id.split("/")[0]} if "/" in model_id else {})})
    aggregate, samples, samples_rel = record_paths(out_dir, dataset_name, model_info, evaluation_id)
    with samples.open("w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n")

    source_details = {
        "helm.run_spec.name": spec["name"],
        "helm.scenario.description": scenario.get("description", ""),
        "helm.metric_specs": json.dumps(spec.get("metric_specs", []), sort_keys=True),
        "helm.per_instance_stats_without_value": str(skipped),
        "helm.run_files_sha256": json.dumps({f: sha256_file(run_dir / f) for f in
                                             ("run_spec.json", "stats.json", "per_instance_stats.json",
                                              "scenario_state.json")}, sort_keys=True),
    }
    doc = {
        "schema_version": SCHEMA_VERSION,
        "evaluation_id": evaluation_id,
        "retrieved_timestamp": str(retrieved_timestamp),
        "source_metadata": {
            "source_name": "helm",
            "source_type": "evaluation_run",
            "source_organization_name": source_organization_name,
            "evaluator_relationship": evaluator_relationship,
            "additional_details": source_details,
        },
        "eval_library": {"name": "helm", "version": eval_library_version},
        "model_info": model_info,
        "evaluation_results": results,
        "detailed_evaluation_results": {
            "format": "jsonl", "file_path": samples_rel, "hash_algorithm": "sha256",
            "checksum": hashlib.sha256(samples.read_bytes()).hexdigest(), "total_rows": len(rows),
        },
    }
    if request_times:
        # These are the times of the generation requests. A HELM run directory has
        # no time for the toxicity scoring of the completions.
        doc["evaluation_timestamp"] = str(request_times[-1])
        source_details["helm.request_datetime_min"] = str(request_times[0])
        source_details["helm.request_datetime_max"] = str(request_times[-1])
        source_details["helm.evaluation_timestamp_meaning"] = \
            "latest generation request; the run has no toxicity scoring time"
    aggregate.write_text(json.dumps(doc, indent=1, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")
    return aggregate, samples
