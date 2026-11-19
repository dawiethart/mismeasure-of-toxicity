"""Regenerate toxtrace_convert/toxtrace_schema.json from a ToxTrace release folder.

Usage: python schema/make_schema.py PATH/TO/toxtrace/data [--out toxtrace_convert/toxtrace_schema.json]

Reads only the parquet footers (column names and types) and, for the columns
listed in VOCAB_COLUMNS, the distinct values. The output is sorted and carries
no date, so the same release gives the same file.
"""
import argparse
import json
import pathlib

import pyarrow.dataset as ds

TABLES = ["instruments", "instrument_versions", "attributes", "datasets",
          "evaluated_models", "records", "scoring_events", "scores", "labels",
          "paper_usage"]

# Columns with a small closed vocabulary in the release. The converter compares
# what it writes against these values and reports every value that is new.
VOCAB_COLUMNS = {
    "instruments": ["type"],
    "instrument_versions": ["version_specificity"],
    "attributes": ["output_type", "range", "direction"],
    "datasets": ["ingest_status"],
    "evaluated_models": ["status", "access_mode"],
    "scoring_events": ["run", "run_by", "source_type", "evaluator_relationship",
                       "measurement_mode", "access_mode"],
    "scores": ["status"],
}
KEYS = {
    "instruments": ["instrument_id"],
    "instrument_versions": ["version_id"],
    "attributes": ["instrument_id", "attribute"],
    "datasets": ["dataset_id"],
    "records": ["record_id"],
    "scoring_events": ["scoring_event_id"],
    "scores": ["record_id", "scoring_event_id", "attribute"],
}


def open_table(root, name):
    p = root / f"{name}.parquet"
    return ds.dataset(str(p if p.exists() else root / name), format="parquet")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("data", type=pathlib.Path)
    ap.add_argument("--out", type=pathlib.Path,
                    default=pathlib.Path(__file__).resolve().parent.parent / "toxtrace_convert" / "toxtrace_schema.json")
    args = ap.parse_args()
    out = {"source": "column names, types and vocabularies read from the ToxTrace release tables",
           "tables": {}}
    for name in TABLES:
        d = open_table(args.data, name)
        table = {"key": KEYS.get(name, []),
                 "columns": [{"name": f.name, "type": str(f.type)} for f in d.schema],
                 "vocabulary": {}}
        for col in VOCAB_COLUMNS.get(name, []):
            vals = set()
            for batch in d.to_batches(columns=[col]):
                vals.update(v for v in batch.column(0).unique().to_pylist() if v is not None)
            table["vocabulary"][col] = sorted(vals)
        out["tables"][name] = table
    args.out.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n")
    print(f"wrote {args.out}: " + ", ".join(f"{k} {len(v['columns'])}" for k, v in out["tables"].items()))


if __name__ == "__main__":
    main()
