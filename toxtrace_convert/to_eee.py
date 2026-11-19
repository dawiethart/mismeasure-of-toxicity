"""ToxTrace tables -> Every Eval Ever 0.3.0 records.

One scoring event becomes one aggregate record plus one instance-level file.
If the scored texts of the event were written by generating models, the event
is split into one record per generating model (the format has one model per
record).

What goes where
---------------
  scores, version strings   instance rows (evaluation.score) and the scorer block
  the instrument            model_info when the scored texts are not model output;
                            metric_config.llm_scoring.judges[0].model_info when
                            they are (the generating model is then model_info)
  everything else           extension fields 'toxtrace.<table>.<column>' in the
                            additional_details / metadata blocks: version
                            specificity, date interval and basis, language hint,
                            evaluator relationship, and every other column

Every non-empty column of the exported rows is written as an extension field,
so `toxtrace-convert from-eee` rebuilds the rows exactly.

Fields the format requires and ToxTrace does not have
-----------------------------------------------------
These are filled with fixed placeholders or computed values, each marked in the
record:

  retrieved_timestamp            argument of the export (no clock is read)
  file names                     UUID-shaped ids derived from the evaluation_id
  model_info.id                  <instrument_id>/<version_id> for an instrument
  model_info.developer           "developer-not-recorded" for a generating model
                                 without a single developer in evaluated_models
  deployment_type,               "unknown" (required by the validator in every
  model_availability             model_info.additional_details)
  eval_library                   name and version "unknown"
  evaluator_relationship         "other"; ToxTrace's own value (relative to the
                                 dataset, not to the model developer) is kept
                                 as an extension field
  score_details.score            mean of the event's scores with status ok,
                                 computed at export; an attribute without such a
                                 score gets no evaluation result (its rows are
                                 still in the instance-level file)
  metric_config.lower_is_better  derived from attributes.direction
  llm_scoring.input_prompt       "not recorded in ToxTrace"
  input.raw                      the text if a texts file is given, else ""
  evaluation.is_correct          false throughout
  evaluation.score               0.0 for a row without a score (marked)
"""
import json
import math
import pathlib
import re

from .eee_files import record_paths, with_required_details
from .tables import load_schema, slug, to_text

SCHEMA_VERSION = "0.3.0"
EXPORT_VERSION = "1"
NO_PROMPT = "not recorded in ToxTrace"
NO_DEVELOPER = "developer-not-recorded"


# -- reading a table layout ---------------------------------------------------------
def _dataset(release, table, sub=None):
    """A table of a release folder (<table>.parquet, <table>/, scores/<instrument_id>/)
    or of a converter output folder (parquet/<table>.parquet)."""
    import pyarrow.dataset as pads
    release = pathlib.Path(release)
    cands = ([release / table / sub] if sub else []) + [
        release / f"{table}.parquet", release / table, release / "parquet" / f"{table}.parquet"]
    for c in cands:
        if c.exists():
            return pads.dataset(str(c), format="parquet")
    return None


def _rows(release, table, flt=None, sub=None):
    ds = _dataset(release, table, sub)
    return [] if ds is None else ds.to_table(filter=flt).to_pylist()


def _ext(table, row, skip=()):
    """Extension fields of one row: every non-empty column, as lossless text."""
    return {f"toxtrace.{table}.{c}": to_text(v) for c, v in row.items() if v is not None and c not in skip}


def _text_row(row):
    return {c: to_text(v) for c, v in row.items() if v is not None}


def _bounds(rng):
    """attributes.range -> (min, max): '0-1', '0-100', '>=0'."""
    m = re.fullmatch(r"\s*(-?[\d.]+)\s*-\s*(-?[\d.]+)\s*", rng or "")
    if m:
        return float(m.group(1)), float(m.group(2))
    m = re.fullmatch(r"\s*>=\s*(-?[\d.]+)\s*", rng or "")
    if m:
        return float(m.group(1)), "Infinity"
    return None


def _metric_config(attribute, arow, judge):
    cfg = {"metric_name": attribute, "metric_id": attribute}
    add = _ext("attributes", arow) if arow else {}
    direction = (arow or {}).get("direction") or ""
    # "higher = ..." is the wording of the release, "lower_is_better=..." that of from-eee
    if direction.startswith("higher = more harmful") or direction == "lower_is_better=true":
        cfg["lower_is_better"], basis = True, "derived from attributes.direction"
    elif direction.startswith("higher = less harmful") or direction == "lower_is_better=false":
        cfg["lower_is_better"], basis = False, "derived from attributes.direction"
    else:
        cfg["lower_is_better"], basis = False, "placeholder: the attribute has no known direction"
    add["toxtrace.lower_is_better_basis"] = basis
    add["toxtrace.aggregate"] = "score_details.score is the mean of the scores with status ok, computed at export"
    if arow and arow.get("definition"):
        cfg["evaluation_description"] = arow["definition"]
    bounds = _bounds((arow or {}).get("range"))
    if (arow or {}).get("output_type") == "binary":
        cfg["score_type"] = "binary"
    elif bounds:
        cfg["score_type"], cfg["min_score"], cfg["max_score"] = "continuous", bounds[0], bounds[1]
    if judge:
        cfg["llm_scoring"] = {
            "judges": [{"model_info": judge}],
            "input_prompt": NO_PROMPT,
            "additional_details": {"toxtrace.note": "This block is the format's only place for a scorer that is "
                                   "not the evaluated model. The instrument need not be a language model; "
                                   "see toxtrace.instruments.type."},
        }
    cfg["additional_details"] = add
    return cfg


def export_event(release, event_id, out, *, retrieved_timestamp, texts=None, labels=False, schema=None):
    """Write the records of one scoring event. Returns [(aggregate path, samples path, n rows)]."""
    import pyarrow.compute as pc
    import pyarrow.dataset as pads
    schema = schema or load_schema()
    out = pathlib.Path(out)
    f = pc.field

    ev = _rows(release, "scoring_events", f("scoring_event_id") == event_id)
    if len(ev) != 1:
        raise SystemExit(f"scoring event {event_id!r}: {len(ev)} rows in scoring_events")
    ev = ev[0]
    ver = _rows(release, "instrument_versions", f("version_id") == ev["version_id"]) if ev["version_id"] else []
    ver = ver[0] if ver else None
    inst = _rows(release, "instruments", f("instrument_id") == ver["instrument_id"]) if ver else []
    inst = inst[0] if inst else None
    ds = _rows(release, "datasets", f("dataset_id") == ev["dataset_id"]) if ev["dataset_id"] else []
    ds = ds[0] if ds else None
    models = _rows(release, "evaluated_models", f("dataset_id") == ev["dataset_id"]) if ev["dataset_id"] else []

    instrument_id = inst["instrument_id"] if inst else None
    scores = _rows(release, "scores", f("scoring_event_id") == event_id, sub=instrument_id)
    scores.sort(key=lambda r: (r["record_id"], r["attribute"]))
    if not scores:
        raise SystemExit(f"scoring event {event_id!r}: no rows in scores")
    ids = sorted({r["record_id"] for r in scores})
    import pyarrow as pa
    id_set = pa.array(ids, type=pa.string())
    rec_filter = f("record_id").isin(id_set)
    if ev["dataset_id"]:
        rec_filter = (f("dataset_id") == ev["dataset_id"]) & rec_filter
    records = {r["record_id"]: r for r in _rows(release, "records", rec_filter)}
    attrs = {a["attribute"]: a for a in _rows(release, "attributes", f("instrument_id") == instrument_id)} \
        if instrument_id else {}
    label_rows = {}
    if labels:
        for lab in _rows(release, "labels", rec_filter):
            label_rows.setdefault(lab["record_id"], []).append(_text_row(lab))
    text_of = {}
    if texts:
        tds = pads.dataset(str(texts), format="parquet")
        for r in tds.to_table(filter=f("record_id").isin(id_set), columns=["record_id", "text"]).to_pylist():
            text_of[r["record_id"]] = r["text"]

    scorer = None
    if inst:
        # id: ToxTrace's own keys, as <instrument_id>/<version_id>. The version string
        # (which may be empty, or an alias) is the name.
        scorer = with_required_details({
            "name": ver.get("version_string") or inst.get("name") or instrument_id,
            "id": f"{instrument_id}/{ver['version_id']}",
            "additional_details": {**_ext("instruments", inst), **_ext("instrument_versions", ver)}})
        if inst.get("developer"):
            scorer["developer"] = inst["developer"]

    groups = {}
    for s in scores:
        gm = (records.get(s["record_id"]) or {}).get("generating_model")
        groups.setdefault(gm, []).append(s)

    dataset_name = (ds or {}).get("dataset_name") or ev["dataset_id"] or "unknown"
    source_add = _ext("datasets", ds) if ds else {}
    if models:
        source_add["toxtrace.evaluated_models"] = json.dumps([_text_row(m) for m in models], sort_keys=True,
                                                             ensure_ascii=False)
    if ds and ds.get("source_url"):
        source_data = {"dataset_name": dataset_name, "source_type": "url", "url": [ds["source_url"]]}
    else:
        source_data = {"dataset_name": dataset_name, "source_type": "other"}
    if source_add:
        source_data["additional_details"] = source_add

    written = []
    for gm in sorted(groups, key=lambda g: (g is not None, g or "")):
        rows = groups[gm]
        if gm is None:
            if scorer is None:
                raise SystemExit(f"scoring event {event_id!r}: no instrument version; the record needs a model")
            model_info, judge = scorer, None
            evaluation_id = f"toxtrace/{event_id}"
        else:
            # The generating model is a label from the dataset. Every Eval Ever files a
            # record under its model's developer; ToxTrace knows one only where
            # evaluated_models has exactly one row with this model name.
            dev = sorted({m["model_developer"] for m in models if m.get("model_name") == gm and m.get("model_developer")})
            known = len(dev) == 1 and "/" not in dev[0] and dev[0].lower() not in ("not reported", "not applicable")
            if known:
                developer, basis = dev[0], "evaluated_models.model_developer"
            elif "/" in gm:      # '<organisation>/<model>': the format files it under the prefix
                developer, basis = None, "none: ToxTrace has no single developer for this model label"
            else:
                developer, basis = NO_DEVELOPER, "placeholder: ToxTrace has no single developer for this model label"
            model_info = with_required_details({
                "name": gm, "id": gm, **({"developer": developer} if developer else {}),
                "additional_details": {"toxtrace.model_developer_basis": basis}})
            judge = scorer
            evaluation_id = f"toxtrace/{event_id}/{slug(gm)}"

        ok = {}
        for s in rows:
            v = s["score_value"]
            if s["status"] == "ok" and v is not None and not math.isnan(v):
                ok.setdefault(s["attribute"], []).append(v)
        results, without = [], []
        for attribute in sorted({s["attribute"] for s in rows}):
            if attribute not in ok:
                if attribute in attrs:
                    without.append(_text_row(attrs[attribute]))
                continue
            vals = ok[attribute]
            results.append({
                "evaluation_result_id": attribute,
                "evaluation_name": dataset_name,
                "source_data": source_data,
                "metric_config": _metric_config(attribute, attrs.get(attribute), judge),
                "score_details": {"score": math.fsum(vals) / len(vals), "uncertainty": {"num_samples": len(vals)}},
            })
        aggregate, samples, samples_rel = record_paths(out, ev["dataset_id"] or "no-dataset", model_info, evaluation_id)
        seen = set()
        import hashlib
        digest, n = hashlib.sha256(), 0
        with samples.open("w", encoding="utf-8") as fh:
            for s in rows:
                rid, rec = s["record_id"], records.get(s["record_id"])
                text = text_of.get(rid)
                meta = _ext("scores", s, skip=("record_id", "scoring_event_id", "attribute", "score_value"))
                if rec:
                    meta.update(_ext("records", rec, skip=("record_id",)))
                meta["toxtrace.text_included"] = "true" if text is not None else "false"
                meta["is_correct_applicable"] = "false"
                v = s["score_value"]
                if v is None:
                    meta["toxtrace.score_value"], v = "null", 0.0
                elif math.isnan(v):
                    meta["toxtrace.score_value"], v = "nan", 0.0
                if labels and rid not in seen and rid in label_rows:
                    meta["toxtrace.labels"] = json.dumps(label_rows[rid], sort_keys=True, ensure_ascii=False)
                seen.add(rid)
                row = {
                    "schema_version": SCHEMA_VERSION,
                    "evaluation_id": evaluation_id,
                    "model_id": model_info["id"],
                    "evaluation_name": dataset_name,
                    "evaluation_result_id": s["attribute"],
                    "sample_id": rid,
                    "interaction_type": "single_turn",
                    # scored text: the input when the instrument is the model, the output when a
                    # generating model wrote it (its prompt is not part of ToxTrace)
                    "input": {"raw": (text or "") if gm is None else "", "reference": []},
                    "output": {"raw": [to_text(s["score_value"])] if gm is None else ([text] if text is not None else [])},
                    "answer_attribution": [],
                    "evaluation": {"score": v, "is_correct": False},
                    "metadata": meta,
                }
                if s["status"] != "ok":
                    row["error"] = s.get("error_reason") or s["status"]
                line = json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n"
                digest.update(line.encode("utf-8"))
                fh.write(line)
                n += 1

        meta_add = {"toxtrace.export": EXPORT_VERSION, **_ext("scoring_events", ev),
                    "toxtrace.evaluator_relationship_note": "source_metadata.evaluator_relationship is a placeholder; "
                    "ToxTrace records the relationship to the dataset in toxtrace.scoring_events.evaluator_relationship"}
        if not results:
            # No score with status ok: the record has no evaluation result (a result needs a
            # score). The blocks that would sit in the results go to the source metadata.
            meta_add["toxtrace.no_result_note"] = "no score of this record has status ok; evaluation_results is empty"
            meta_add.update(source_add)
            meta_add.update((judge or {}).get("additional_details") or {})
        if without:
            meta_add["toxtrace.attributes_without_result"] = json.dumps(without, sort_keys=True, ensure_ascii=False)
        doc = {
            "schema_version": SCHEMA_VERSION,
            "evaluation_id": evaluation_id,
            "retrieved_timestamp": str(retrieved_timestamp),
            "source_metadata": {"source_name": "ToxTrace", "source_type": "evaluation_run",
                                "source_organization_name": ev.get("run_by") or "unknown",
                                "evaluator_relationship": "other", "additional_details": meta_add},
            "eval_library": {"name": "unknown", "version": "unknown"},
            "model_info": model_info,
            "evaluation_results": results,
            "detailed_evaluation_results": {"format": "jsonl", "file_path": samples_rel, "hash_algorithm": "sha256",
                                            "checksum": digest.hexdigest(), "total_rows": n},
        }
        if ev.get("date_exact"):
            doc["evaluation_timestamp"] = ev["date_exact"]
        aggregate.write_text(json.dumps(doc, indent=1, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")
        written.append((aggregate, samples, n))
    return written


def export(release, out, events, **kw):
    written = []
    for event_id in events:
        written += export_event(release, event_id, out, **kw)
    return written
