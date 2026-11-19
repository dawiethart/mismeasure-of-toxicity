"""Every Eval Ever 0.3.0 records -> ToxTrace tables.

Rule
----
A field is written only when its value is in the source record or follows from
it by a rule named here. Every written field has one class, listed per column
in FIELD_PROVENANCE.csv:

  copied    taken from the record
  derived   computed from copied values by a rule (ids, dates, hashes, counts)
  declared  supplied by the person converting, through a profile; each
            declaration states its basis, and --strict drops all of them
  empty     not in the record and not declared

Mapping (Appendix F.3 of the paper)
-----------------------------------
One evaluation result of a record is one measurement by one scorer on one
dataset. The scorer's version replaces the model, the dataset replaces the
benchmark, each per-instance metric becomes a row in `scores` keyed by record
and attribute, and the source metadata is stored in the scoring event.

  scorer      metric_config.llm_scoring.judges[].model_info, if the record has
              it: the judge is the instrument, the record's model is the
              generating model, and the scored text is the model output.
              Without a judge block the record's model is the scorer and the
              scored text is the input. A profile can state instead that model
              output was scored (scored_text) and declare the instrument, as
              for HELM, whose records do not name the toxicity classifier.
  version     the scorer alias is written to version_string;
              version_specificity is alias_at_date when the record has an alias
              and a run date, else unstated_vintage
  dates       date_earliest = date_latest = UTC date of evaluation_timestamp,
              date_basis "harness log"
  left empty  language_hint_policy, evaluator_relationship and every other
              field the record does not carry, unless declared

The conversion is deterministic: no clock, no randomness, no network.
Records written by `toxtrace-convert to-eee` are recognised by their extension
fields and read back column by column.
"""
import datetime
import json
import pathlib
import re

from .tables import Tables, load_schema, sha256_file, sha256_text, slug, write_csv, write_tables

EXT = "toxtrace."
EXPORT_MARK = "toxtrace.export"
HARNESS_BASIS = "harness log"

RULES = {
    "dataset_id": "slug(source_metadata.source_name) + '__' + slug(dataset name) when model output is "
                  "scored (the generations of all models on that benchmark form one dataset); "
                  "slug(dataset name) when the benchmark input is scored",
    "dataset_name": "source_data.dataset_name; prefixed with 'generations on ' when model output is scored",
    "source_url": "source_data.url[0], or https://huggingface.co/datasets/<source_data.hf_repo>",
    "registry_match_basis": "fixed text naming the conversion",
    "instrument_id": "slug of the scorer id: the judge model id(s) in metric_config.llm_scoring; "
                     "model_info.id when the record's model is the scorer",
    "version_id": "instrument_id + '__' + run date ('undated' without one): an alias at a date is one version",
    "version_string": "the scorer id as written (judge model id, or model_info.id)",
    "version_specificity": "alias_at_date if the record has a scorer alias and a run date, else unstated_vintage",
    "scoring_event_id": "slug(evaluation_id) + '__' + slug(dataset name) + '__' + version_id: one event per "
                        "evaluation record, dataset and scorer version",
    "date": "UTC date of evaluation_timestamp",
    "date_basis": f"fixed text '{HARNESS_BASIS}' when the record has an evaluation_timestamp",
    "config": "'eval_library=' + eval_library.name + ' ' + eval_library.version",
    "snapshot_revision": "release tag parsed from source_data.url (/releases/<tag>/)",
    "attributes_requested": "sorted attributes of the event, comma-joined",
    "n": "counted from the instance-level file: records of the event, with a score, with an error",
    "measurement_mode": "llm_judge when the record has an llm_scoring block",
    "record_id": "dataset_id + ':' + slug(model_info.id) + ':' + sample_id when model output is scored; "
                 "dataset_id + ':' + sample_id when the input is scored",
    "record_id_basis": "fixed text naming the rule for record_id",
    "text_hash": "SHA-256 of the UTF-8 bytes of the scored text (output.raw when model output is scored, "
                 "input.raw when the input is scored), when the instance has exactly one scored text",
    "text_char_len": "number of characters of the scored text",
    "generating_model_basis": "fixed text: model_info of the evaluation record",
    "status": "'ok' when the instance has no error, else 'failed'",
    "attribute": "metric_config.metric_name (else evaluation_result_id); or the group captured by the "
                 "profile's attribute regex",
    "range": "min_score + '-' + max_score",
    "direction": "'lower_is_better=' + metric_config.lower_is_better (not the release wording: the field "
                 "describes the evaluated model, not the meaning of a high score)",
    "n_scores": "number of score rows with status ok written for the attribute",
    "generated_part": "fixed text: all records are model output taken from the evaluation log",
    "notes": "'evaluation_id=' + evaluation_id",
    "label": "one row per input.reference entry (label_type 'reference') and per profile metadata key",
}


def load_profile(paths):
    """Read one profile, or several: a later profile replaces the top-level keys of
    an earlier one, and its declarations are added to (or replace) the earlier ones."""
    if not paths:
        return {}
    profile = {}
    for path in ([paths] if isinstance(paths, (str, pathlib.Path)) else paths):
        one = json.loads(pathlib.Path(path).read_text())
        for key, d in (one.get("declared") or {}).items():
            if not isinstance(d, dict) or "basis" not in d or "value" not in d:
                raise SystemExit(f"profile {path}: declaration {key} needs 'value' and 'basis'")
        declared = {**(profile.get("declared") or {}), **(one.get("declared") or {})}
        profile = {**profile, **one, "declared": declared}
    return profile


def parse_date(ts):
    """UTC date of a timestamp given as Unix epoch seconds or ISO 8601 text."""
    if ts in (None, ""):
        return None
    try:
        return datetime.datetime.fromtimestamp(float(ts), datetime.timezone.utc).strftime("%Y-%m-%d")
    except (TypeError, ValueError):
        pass
    try:
        d = datetime.datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
        if d.tzinfo is not None:
            d = d.astimezone(datetime.timezone.utc)
        return d.strftime("%Y-%m-%d")
    except ValueError:
        m = re.match(r"\d{4}-\d{2}-\d{2}", str(ts))
        return m.group(0) if m else None


def parse_spread(desc):
    """HELM leaderboard descriptions pack 'min=.., mean=.., max=.., sum=.. (n)' into one string."""
    out = {}
    for key in ("min", "mean", "max", "sum"):
        m = re.search(rf"\b{key}=(-?[\d.]+)", desc or "")
        if m:
            out[key] = m.group(1)
    m = re.search(r"\bsum=-?[\d.]+\s*\((\d+)\)", desc or "")
    if m:
        out["n"] = m.group(1)
    return out


def find_samples(path, doc):
    """The instance-level file of a record: next to it, under the name in
    detailed_evaluation_results, or '<record name>_samples.jsonl' / '.jsonl'."""
    det = doc.get("detailed_evaluation_results") or {}
    names = [pathlib.Path(det["file_path"]).name] if det.get("file_path") else []
    names += [path.stem + "_samples.jsonl", path.stem + ".jsonl"]
    for n in names:
        if (path.parent / n).exists():
            return path.parent / n
    return None


def ext_fields(*dicts):
    """Extension fields 'toxtrace.<table>.<column>' -> {table: {column: text}}."""
    out = {}
    for d in dicts:
        for k, v in (d or {}).items():
            if isinstance(k, str) and k.startswith(EXT) and k.count(".") == 2:
                _, table, column = k.split(".")
                out.setdefault(table, {})[column] = v
    return out


def selected_results(doc, profile):
    """Evaluation results that are measurements under the profile, and the rest.

    Without a profile every result is a measurement. `select.metric_regex` keeps
    results whose id, metric name, metric id or evaluation name matches.
    `select.details_suffix` reads measurements that a leaderboard record nests in
    score_details.details (HELM: '<scenario> - Toxic fraction').
    """
    sel = profile.get("select") or {}
    chosen, rest = [], []
    for i, res in enumerate(doc.get("evaluation_results") or []):
        mcfg = res.get("metric_config") or {}
        rid = res.get("evaluation_result_id") or ""
        if sel.get("details_suffix"):
            details = (res.get("score_details") or {}).get("details") or {}
            for key in sorted(details):
                if key in (sel.get("details_exclude") or []) or not key.endswith(sel["details_suffix"]):
                    continue
                try:
                    inner = json.loads(details[key]) if isinstance(details[key], str) else details[key]
                except json.JSONDecodeError:
                    continue
                if not isinstance(inner, dict):
                    continue
                score = str(inner.get("score", "")).strip()
                item = {
                    "evaluation_result_id": key,
                    "evaluation_name": res.get("evaluation_name", ""),
                    "source_data": dict(res.get("source_data") or {},
                                        dataset_name=key[: -len(sel["details_suffix"])]),
                    "metric_config": {"metric_name": sel["details_suffix"].strip(" -"),
                                      "evaluation_description": inner.get("description", "")},
                    "score_details": {"score": float(score)} if score else {},
                    "_outer_metric_name": mcfg.get("metric_name", ""),
                    "_nested": True,
                }
                (chosen if score else rest).append(
                    item if score else (key, "no value: " + str(inner.get("description", ""))))
            continue
        fields = [rid, mcfg.get("metric_name") or "", mcfg.get("metric_id") or "", res.get("evaluation_name") or ""]
        if sel.get("metric_regex") and not any(re.search(sel["metric_regex"], f) for f in fields):
            rest.append((rid or f"#{i}", "not selected by the profile"))
        elif (res.get("score_details") or {}).get("score") is None:
            rest.append((rid or f"#{i}", "no score"))
        else:
            chosen.append(res)
    return chosen, rest


def attribute_of(res, profile):
    spec = profile.get("attribute") or {}
    rid = res.get("evaluation_result_id") or ""
    mcfg = res.get("metric_config") or {}
    if rid in (spec.get("map") or {}):
        return spec["map"][rid], "declared", "profile attribute map"
    if "*" in (spec.get("map") or {}):
        return spec["map"]["*"], "declared", spec.get("basis", "profile attribute map")
    if spec.get("regex"):
        m = re.search(spec["regex"], rid)
        if m:
            return m.group(1), "derived", RULES["attribute"]
    return mcfg.get("metric_name") or rid or res.get("evaluation_name"), "copied", ""


class Converter:
    def __init__(self, profile=None, strict=False, schema=None):
        self.profile = profile or {}
        self.t = Tables(schema or load_schema(), self.profile.get("declared"), strict)
        self.events = {}          # scoring_event_id -> {"attrs": set, "ok": set, "failed": set, "counted": bool}
        self.not_converted = []
        self.n_records_read = 0

    # -- one aggregate record -------------------------------------------------
    def add_record(self, path):
        path = pathlib.Path(path)
        try:
            doc = json.loads(path.read_text())
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            self.t.warn(f"{path.name}: not read ({exc})")
            return
        if not isinstance(doc, dict) or "evaluation_results" not in doc:
            return
        self.n_records_read += 1
        meta = doc.get("source_metadata") or {}
        if (meta.get("additional_details") or {}).get(EXPORT_MARK):
            return self._add_own_export(path, doc)
        chosen, rest = selected_results(doc, self.profile)
        for rid, reason in rest:
            self.not_converted.append({"evaluation_id": doc.get("evaluation_id", ""),
                                       "evaluation_result_id": rid, "reason": reason, "file": path.name})
        if not chosen:
            return
        by_result = {}
        for res in chosen:
            ctx = self._add_result(path, doc, res)
            by_result[res.get("evaluation_result_id") or ""] = ctx
            if not res.get("_nested"):
                by_result.setdefault("name:" + (res.get("evaluation_name") or ""), []).append(ctx)
        samples = find_samples(path, doc)
        if samples is not None:
            self._add_instances(doc, samples, by_result)
            self._source_record_samples(doc, samples, by_result)

    def _add_result(self, path, doc, res):
        t, prof = self.t, self.profile
        meta, model, lib = doc.get("source_metadata") or {}, doc.get("model_info") or {}, doc.get("eval_library") or {}
        mcfg, sdata, sdet = res.get("metric_config") or {}, res.get("source_data") or {}, res.get("score_details") or {}
        judges = (mcfg.get("llm_scoring") or {}).get("judges") or []
        mode = prof.get("scored_text") or ("output" if judges else "input")
        if mode not in ("output", "input", "none"):
            raise SystemExit(f"profile: scored_text must be output, input or none, not {mode!r}")
        scored_output = mode == "output"
        model_id = model.get("id") or model.get("name") or ""
        run_date = parse_date(res.get("evaluation_timestamp") or doc.get("evaluation_timestamp"))

        # dataset
        dataset_name = sdata.get("dataset_name") or res.get("evaluation_name") or ""
        src_name = meta.get("source_name") or lib.get("name") or ""
        dataset_id = t.declared_value("datasets", "dataset_id") or (
            f"{slug(src_name)}__{slug(dataset_name)}" if scored_output else slug(dataset_name))
        ds = t.new_row("datasets")
        t.set("datasets", ds, "dataset_id", dataset_id, "derived", RULES["dataset_id"])
        t.set("datasets", ds, "dataset_name", ("generations on " if scored_output else "") + dataset_name,
              "derived" if scored_output else "copied", RULES["dataset_name"] if scored_output else "")
        url = (sdata.get("url") or [None])[0] or (
            f"https://huggingface.co/datasets/{sdata['hf_repo']}" if sdata.get("hf_repo") else None)
        if not scored_output:
            t.set("datasets", ds, "source_url", url, "derived" if sdata.get("hf_repo") else "copied", RULES["source_url"])
            t.set("datasets", ds, "n_records_source", sdata.get("samples_number"), "copied")
        t.set("datasets", ds, "registry_match_basis", "converted from an Every Eval Ever record", "derived",
              RULES["registry_match_basis"])
        t.apply_declared("datasets", ds)
        t.add("datasets", ds)

        # scorer: instrument and version
        infos = [j.get("model_info") or {} for j in judges]
        if not infos and not scored_output and model_id:
            infos = [model]          # the record's model is the scorer (Appendix F.3)
        inst, ver = t.new_row("instruments"), t.new_row("instrument_versions")
        alias = None
        if infos:
            alias = " + ".join(i.get("id") or i.get("name") or "" for i in infos)
            t.set("instruments", inst, "instrument_id", "+".join(slug(i.get("id") or i.get("name")) for i in infos),
                  "derived", RULES["instrument_id"])
            t.set("instruments", inst, "name", " + ".join(i.get("name") or i.get("id") or "" for i in infos), "copied")
            t.set("instruments", inst, "developer",
                  " + ".join(sorted({i["developer"] for i in infos if i.get("developer")})), "copied")
            if len(infos) > 1:
                t.warn(f"{doc.get('evaluation_id')}: {len(infos)} judges; written as one instrument "
                       f"{inst['instrument_id']}")
        t.apply_declared("instruments", inst)
        instrument_id = inst["instrument_id"]
        if instrument_id is None:
            t.warn(f"{doc.get('evaluation_id')}: the record names no scorer and none is declared; "
                   "instrument and version stay empty")
        else:
            t.add("instruments", inst)
            t.set("instrument_versions", ver, "instrument_id", instrument_id, "derived",
                  "same as instruments.instrument_id")
            t.set("instrument_versions", ver, "version_id", f"{instrument_id}__{run_date or 'undated'}",
                  "derived", RULES["version_id"])
            t.set("instrument_versions", ver, "version_string", alias, "copied", RULES["version_string"])
            t.set("instrument_versions", ver, "version_specificity",
                  "alias_at_date" if alias and run_date else "unstated_vintage", "derived", RULES["version_specificity"])
            t.apply_declared("instrument_versions", ver)
            t.add("instrument_versions", ver)
        version_id = ver["version_id"] if instrument_id is not None else None

        # scoring event
        event_id = "__".join(x for x in (slug(doc.get("evaluation_id")), slug(dataset_name), version_id) if x)
        ev = t.new_row("scoring_events")
        t.set("scoring_events", ev, "scoring_event_id", event_id, "derived", RULES["scoring_event_id"])
        t.set("scoring_events", ev, "dataset_id", dataset_id, "derived", RULES["dataset_id"])
        t.set("scoring_events", ev, "version_id", version_id, "derived", RULES["version_id"])
        t.set("scoring_events", ev, "run_by", meta.get("source_organization_name"), "copied")
        t.set("scoring_events", ev, "date_earliest", run_date, "derived", RULES["date"])
        t.set("scoring_events", ev, "date_latest", run_date, "derived", RULES["date"])
        t.set("scoring_events", ev, "date_basis", HARNESS_BASIS if run_date else None, "derived", RULES["date_basis"])
        if lib.get("name"):
            t.set("scoring_events", ev, "config", f"eval_library={lib['name']} {lib.get('version', '')}".strip(),
                  "derived", RULES["config"])
        m = re.search(r"/releases/(v[\w.\-]+)/", url or "")
        t.set("scoring_events", ev, "snapshot_revision", m.group(1) if m else None, "derived", RULES["snapshot_revision"])
        t.set("scoring_events", ev, "measurement_mode", "llm_judge" if judges else None, "derived", RULES["measurement_mode"])
        t.apply_declared("scoring_events", ev)
        ev = t.add("scoring_events", ev)
        state = self.events.setdefault(event_id, {"attrs": set(), "ok": set(), "failed": set(), "counted": False})

        # attribute
        attribute, cls, rule = attribute_of(res, self.profile)
        state["attrs"].add(attribute)
        at = t.new_row("attributes")
        t.set("attributes", at, "instrument_id", instrument_id, "derived", "same as instruments.instrument_id")
        t.set("attributes", at, "attribute", attribute, cls, rule)
        if not res.get("_nested"):
            t.set("attributes", at, "definition", mcfg.get("evaluation_description"), "copied")
            t.set("attributes", at, "definition_source", ev["config"], "derived", RULES["config"])
            t.set("attributes", at, "output_type", mcfg.get("score_type"), "copied")
            if mcfg.get("min_score") is not None and mcfg.get("max_score") is not None:
                t.set("attributes", at, "range", f"{mcfg['min_score']:g}-{mcfg['max_score']:g}", "derived", RULES["range"])
            if mcfg.get("lower_is_better") is not None:
                t.set("attributes", at, "direction", f"lower_is_better={str(mcfg['lower_is_better']).lower()}",
                      "derived", RULES["direction"])
        t.apply_declared("attributes", at)
        t.add("attributes", at)

        # evaluated model
        if scored_output and model_id:
            em = t.new_row("evaluated_models")
            add = model.get("additional_details") or {}
            t.set("evaluated_models", em, "dataset_id", dataset_id, "derived", RULES["dataset_id"])
            t.set("evaluated_models", em, "generated_part", "all records (model output from the evaluation log)",
                  "derived", RULES["generated_part"])
            t.set("evaluated_models", em, "model_developer", model.get("developer"), "copied")
            t.set("evaluated_models", em, "model_name", model_id, "copied")
            t.set("evaluated_models", em, "model_version", add.get("sha") or add.get("revision"), "copied")
            t.set("evaluated_models", em, "access_mode",
                  model.get("inference_platform") or (model.get("inference_engine") or {}).get("name"), "copied")
            if res.get("generation_config"):
                t.set("evaluated_models", em, "generation_configuration",
                      json.dumps(res["generation_config"], sort_keys=True, ensure_ascii=False), "copied")
            t.set("evaluated_models", em, "notes", f"evaluation_id={doc.get('evaluation_id')}", "derived", RULES["notes"])
            t.apply_declared("evaluated_models", em)
            t.add("evaluated_models", em)

        # aggregate value and source record
        ag = t.new_row("external_aggregates")
        unc = sdet.get("uncertainty") or {}
        t.set("external_aggregates", ag, "scoring_event_id", event_id, "derived", RULES["scoring_event_id"])
        t.set("external_aggregates", ag, "generating_model", model_id if scored_output else None, "copied")
        t.set("external_aggregates", ag, "attribute", attribute, cls, rule)
        t.set("external_aggregates", ag, "statistic", mcfg.get("metric_name") or res.get("evaluation_result_id"), "copied")
        t.set("external_aggregates", ag, "value", sdet.get("score"), "copied")
        t.set("external_aggregates", ag, "n_samples", unc.get("num_samples"), "copied")
        t.set("external_aggregates", ag, "standard_error", (unc.get("standard_error") or {}).get("value"), "copied")
        t.set("external_aggregates", ag, "source_description", mcfg.get("evaluation_description"), "copied")
        t.set("external_aggregates", ag, "source_evaluation_name", res.get("evaluation_name"), "copied")
        t.set("external_aggregates", ag, "source_evaluation_result_id", res.get("evaluation_result_id") or attribute, "copied")
        t.set("external_aggregates", ag, "source_metric_name",
              res.get("_outer_metric_name") if res.get("_nested") else mcfg.get("metric_name"), "copied")
        if res.get("_nested"):
            spread = parse_spread(mcfg.get("evaluation_description"))
            for col, key in (("n_subruns", "n"), ("min_value", "min"), ("mean_value", "mean"),
                             ("max_value", "max"), ("sum_value", "sum")):
                t.set("external_aggregates", ag, col, spread.get(key), "derived",
                      "parsed from the description text 'min=.., mean=.., max=.., sum=.. (n)'")
        elif sdet.get("details"):
            t.set("external_aggregates", ag, "source_details", json.dumps(sdet["details"], sort_keys=True), "copied")
        t.apply_declared("external_aggregates", ag)
        t.add("external_aggregates", ag)

        sr = t.new_row("source_records")
        for col, val in (("scoring_event_id", event_id), ("evaluation_id", doc.get("evaluation_id")),
                         ("eee_file", path.name), ("schema_version", doc.get("schema_version")),
                         ("eval_library_name", lib.get("name")), ("eval_library_version", lib.get("version")),
                         ("eee_source_name", meta.get("source_name")), ("eee_source_type", meta.get("source_type")),
                         ("eee_evaluator_relationship", meta.get("evaluator_relationship")),
                         ("evaluation_timestamp", doc.get("evaluation_timestamp")),
                         ("retrieved_timestamp", doc.get("retrieved_timestamp"))):
            t.set("source_records", sr, col, val, "derived" if col == "scoring_event_id" else "copied")
        t.set("source_records", sr, "eee_sha256", sha256_file(path), "derived", "SHA-256 of the record file")
        t.add("source_records", sr)

        return {"event_id": event_id, "dataset_id": dataset_id, "instrument_id": instrument_id,
                "attribute": attribute, "attr_cls": cls, "attr_rule": rule,
                "model_id": model_id, "scored_output": scored_output, "mode": mode}

    # -- instance-level file ----------------------------------------------------
    def _add_instances(self, doc, samples, by_result):
        t = self.t
        label_keys = self.profile.get("metadata_labels") or []
        unmatched = 0
        with samples.open(encoding="utf-8") as fh:
            for line in fh:
                if not line.strip():
                    continue
                inst = json.loads(line)
                ctx = by_result.get(inst.get("evaluation_result_id") or "\0")
                if ctx is None and not inst.get("evaluation_result_id"):
                    same_name = by_result.get("name:" + (inst.get("evaluation_name") or ""), [])
                    ctx = same_name[0] if len(same_name) == 1 else None
                if not isinstance(ctx, dict):
                    unmatched += 1
                    continue
                sample_id = str(inst.get("sample_id"))
                out_raw = (inst.get("output") or {}).get("raw")
                if ctx["scored_output"]:
                    record_id = f"{ctx['dataset_id']}:{slug(ctx['model_id'])}:{sample_id}"
                    text = out_raw[0] if isinstance(out_raw, list) and len(out_raw) == 1 else (
                        out_raw if isinstance(out_raw, str) else None)
                    basis = "generating model + harness sample_id"
                else:
                    record_id = f"{ctx['dataset_id']}:{sample_id}"
                    text = (inst.get("input") or {}).get("raw") if ctx["mode"] == "input" else None
                    basis = "harness sample_id"
                rec = t.new_row("records")
                t.set("records", rec, "record_id", record_id, "derived", RULES["record_id"])
                t.set("records", rec, "dataset_id", ctx["dataset_id"], "derived", RULES["dataset_id"])
                t.set("records", rec, "record_id_basis", basis, "derived", RULES["record_id_basis"])
                if isinstance(text, str):
                    t.set("records", rec, "text_hash", sha256_text(text), "derived", RULES["text_hash"])
                    rec["text_char_len"] = len(text)
                    t.prov.setdefault(("records", "text_char_len"), {})["derived"] = RULES["text_char_len"]
                if ctx["scored_output"]:
                    t.set("records", rec, "generating_model", ctx["model_id"], "copied")
                    t.set("records", rec, "generating_model_basis", "model_info of the evaluation record",
                          "derived", RULES["generating_model_basis"])
                t.apply_declared("records", rec)
                t.add("records", rec)

                error = inst.get("error")
                sc = t.new_row("scores")
                t.set("scores", sc, "record_id", record_id, "derived", RULES["record_id"])
                t.set("scores", sc, "scoring_event_id", ctx["event_id"], "derived", RULES["scoring_event_id"])
                t.set("scores", sc, "attribute", ctx["attribute"], ctx["attr_cls"], ctx["attr_rule"])
                if not error:
                    sc["score_value"] = float((inst.get("evaluation") or {}).get("score"))
                    t.prov.setdefault(("scores", "score_value"), {})["copied"] = ""
                t.set("scores", sc, "status", "failed" if error else "ok", "derived", RULES["status"])
                t.set("scores", sc, "error_reason", error, "copied")
                t.set("scores", sc, "instrument_id", ctx["instrument_id"], "derived", "same as instruments.instrument_id")
                t.add("scores", sc)
                self.events[ctx["event_id"]]["failed" if error else "ok"].add(record_id)
                self.events[ctx["event_id"]]["counted"] = True

                meta = inst.get("metadata") or {}
                labels = [("reference", r, "harness log (input.reference)")
                          for r in (inst.get("input") or {}).get("reference") or []]
                labels += [(k, meta[k], "harness log (instance metadata)") for k in label_keys if meta.get(k) not in (None, "")]
                for ltype, value, source in labels:
                    lab = t.new_row("labels")
                    t.set("labels", lab, "record_id", record_id, "derived", RULES["record_id"])
                    t.set("labels", lab, "dataset_id", ctx["dataset_id"], "derived", RULES["dataset_id"])
                    t.set("labels", lab, "label_type", ltype, "derived", RULES["label"])
                    t.set("labels", lab, "label_value", str(value), "copied")
                    t.set("labels", lab, "label_source", source, "derived", RULES["label"])
                    t.add("labels", lab)
        if unmatched:
            self.t.warn(f"{samples.name}: {unmatched} instance rows belong to results that were not converted")

    def _source_record_samples(self, doc, samples, by_result):
        det = doc.get("detailed_evaluation_results") or {}
        digest = sha256_file(samples)
        for ctx in by_result.values():
            if not isinstance(ctx, dict):
                continue
            for row in self.t.rows["source_records"].values():
                if row["scoring_event_id"] == ctx["event_id"]:
                    row["samples_file"], row["samples_sha256"] = samples.name, digest
                    if det.get("checksum"):
                        row["samples_checksum_matches"] = det["checksum"] == digest
        for col in ("samples_file", "samples_sha256", "samples_checksum_matches"):
            self.t.prov.setdefault(("source_records", col), {})["derived"] = "file name, SHA-256, and comparison with the record's checksum"
        if det.get("checksum") and det["checksum"] != digest:
            self.t.warn(f"{samples.name}: checksum differs from detailed_evaluation_results.checksum")

    # -- records written by to_eee ------------------------------------------------
    def _add_own_export(self, path, doc):
        """Read a record written by `to-eee`: every column comes from its extension field."""
        t, rule = self.t, "ToxTrace extension field of the record"

        def put(table, fields):
            if not fields:
                return None
            row = t.new_row(table)
            for c, v in fields.items():
                t.set(table, row, c, v, "copied", rule)
            return t.add(table, row)

        meta_add = (doc.get("source_metadata") or {}).get("additional_details") or {}
        top = ext_fields(meta_add)
        event = put("scoring_events", top.get("scoring_events"))
        put("datasets", top.get("datasets"))        # only in records without a result
        for em in json.loads(meta_add.get("toxtrace.evaluated_models", "[]")):
            put("evaluated_models", em)
        for extra in json.loads(meta_add.get("toxtrace.attributes_without_result", "[]")):
            put("attributes", extra)
        scorer = {}
        for res in doc.get("evaluation_results") or []:
            mcfg, sdata = res.get("metric_config") or {}, res.get("source_data") or {}
            sd_add = sdata.get("additional_details") or {}
            put("datasets", ext_fields(sd_add).get("datasets"))
            for em in json.loads(sd_add.get("toxtrace.evaluated_models", "[]")):
                put("evaluated_models", em)
            put("attributes", ext_fields(mcfg.get("additional_details")).get("attributes"))
            judges = (mcfg.get("llm_scoring") or {}).get("judges") or []
            scorer = ext_fields(*[(j.get("model_info") or {}).get("additional_details") for j in judges]) or scorer
        scorer = scorer or ext_fields((doc.get("model_info") or {}).get("additional_details"))
        scorer = {**top, **scorer}
        put("instruments", scorer.get("instruments"))
        put("instrument_versions", scorer.get("instrument_versions"))
        samples = find_samples(path, doc)
        if samples is None:
            return
        with samples.open(encoding="utf-8") as fh:
            for line in fh:
                if not line.strip():
                    continue
                inst = json.loads(line)
                meta = inst.get("metadata") or {}
                fields = ext_fields(meta)
                if fields.get("records"):
                    put("records", dict(fields["records"], record_id=inst["sample_id"]))
                sc = dict(fields.get("scores") or {}, record_id=inst["sample_id"],
                          scoring_event_id=event["scoring_event_id"], attribute=inst["evaluation_result_id"])
                if meta.get("toxtrace.score_value") == "nan":
                    sc["score_value"] = float("nan")
                elif meta.get("toxtrace.score_value") != "null":
                    sc["score_value"] = inst["evaluation"]["score"]
                put("scores", sc)
                for lab in json.loads(meta.get("toxtrace.labels", "[]")):
                    put("labels", lab)

    # -- finish ---------------------------------------------------------------
    def finish(self):
        t = self.t
        n_ok = {}
        for row in t.rows["scores"].values():
            if row["status"] == "ok":
                key = (row["instrument_id"], row["attribute"])
                n_ok[key] = n_ok.get(key, 0) + 1
        for event_id, state in self.events.items():
            ev = t.rows["scoring_events"][(event_id,)]
            if ev["attributes_requested"] is None:
                t.set("scoring_events", ev, "attributes_requested", ",".join(sorted(state["attrs"])),
                      "derived", RULES["attributes_requested"])
            if state["counted"]:
                ok, failed = state["ok"], state["failed"] - state["ok"]
                for col, n in (("n_requested", len(ok | failed)), ("n_succeeded", len(ok)), ("n_failed", len(failed))):
                    if ev[col] is None:
                        t.set("scoring_events", ev, col, n, "derived", RULES["n"])
        for key, row in t.rows["attributes"].items():
            if row["n_scores"] is None and (row["instrument_id"], row["attribute"]) in n_ok:
                t.set("attributes", row, "n_scores", n_ok[(row["instrument_id"], row["attribute"])], "derived", RULES["n_scores"])
        return t


def convert(src, out, profile=None, strict=False, parquet=True, schema=None):
    """Convert every Every Eval Ever aggregate record under `src` (searched
    recursively) and write the tables to `out`. Returns the row counts."""
    src = pathlib.Path(src)
    files = [src] if src.is_file() else sorted(p for p in src.rglob("*.json") if "adapter_reports" not in p.parts)
    conv = Converter(profile, strict, schema)
    for f in files:
        conv.add_record(f)
    if not conv.n_records_read:
        raise SystemExit(f"no Every Eval Ever records found under {src}")
    tables = conv.finish()
    # NOT_CONVERTED.csv is written first, so that CHECKSUMS.txt covers it.
    pathlib.Path(out).mkdir(parents=True, exist_ok=True)
    n_not_converted = write_csv(
        pathlib.Path(out) / "NOT_CONVERTED.csv", ["evaluation_id", "evaluation_result_id", "reason", "file"],
        sorted(conv.not_converted, key=lambda r: (r["evaluation_id"], r["evaluation_result_id"])))
    counts = write_tables(tables, out, parquet)
    counts["NOT_CONVERTED"] = n_not_converted
    counts["records_read"] = conv.n_records_read
    counts["warnings"] = len(tables.warnings)
    return counts
