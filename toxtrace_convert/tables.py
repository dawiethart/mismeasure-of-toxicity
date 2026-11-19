"""ToxTrace tables: schema, typed rows, field provenance, writers.

The schema (column names, types, vocabularies) is read from
toxtrace_schema.json next to this file, which is generated from the release
tables by schema/make_schema.py. Nothing about the release schema is typed in by hand.
"""
import csv
import hashlib
import json
import pathlib
import re

SCHEMA_FILE = pathlib.Path(__file__).resolve().parent / "toxtrace_schema.json"

# Tables that exist only on the converter side. They keep what an evaluation
# record carries and the release tables have no column for.
EXTRA_TABLES = {
    "external_aggregates": {
        "key": ["scoring_event_id", "source_evaluation_result_id"],
        "columns": [("scoring_event_id", "string"), ("generating_model", "string"),
                    ("attribute", "string"), ("statistic", "string"), ("value", "double"),
                    ("n_samples", "int64"), ("standard_error", "double"),
                    ("threshold_value", "double"), ("n_subruns", "int64"),
                    ("min_value", "double"), ("mean_value", "double"), ("max_value", "double"),
                    ("sum_value", "double"), ("source_description", "string"),
                    ("source_evaluation_name", "string"),
                    ("source_evaluation_result_id", "string"),
                    ("source_metric_name", "string"), ("source_details", "string")],
    },
    "source_records": {
        "key": ["scoring_event_id"],
        "columns": [("scoring_event_id", "string"), ("evaluation_id", "string"),
                    ("eee_file", "string"), ("eee_sha256", "string"),
                    ("schema_version", "string"), ("eval_library_name", "string"),
                    ("eval_library_version", "string"), ("eee_source_name", "string"),
                    ("eee_source_type", "string"), ("eee_evaluator_relationship", "string"),
                    ("evaluation_timestamp", "string"), ("retrieved_timestamp", "string"),
                    ("samples_file", "string"), ("samples_sha256", "string"),
                    ("samples_checksum_matches", "bool")],
    },
}

CLASSES = ("copied", "derived", "declared", "empty")


def slug(text):
    return re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")


def sha256_text(text):
    """SHA-256 of the UTF-8 bytes, no normalisation: the rule of records.text_hash."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_schema(path=None):
    doc = json.loads(pathlib.Path(path or SCHEMA_FILE).read_text())
    tables = {}
    for name, t in doc["tables"].items():
        tables[name] = {"key": t["key"], "types": {c["name"]: c["type"] for c in t["columns"]},
                        "vocabulary": t.get("vocabulary", {})}
    for name, t in EXTRA_TABLES.items():
        tables[name] = {"key": t["key"], "types": dict(t["columns"]), "vocabulary": {}}
    return tables


def cast(value, typ):
    """Cast a value to the column type. None and '' stay None (a null)."""
    if value is None or value == "":
        return None
    if typ == "string":
        return value if isinstance(value, str) else json.dumps(value, sort_keys=True, ensure_ascii=False)
    if typ == "bool":
        if isinstance(value, bool):
            return value
        if str(value).lower() in ("true", "1"):
            return True
        if str(value).lower() in ("false", "0"):
            return False
        raise ValueError(f"not a boolean: {value!r}")
    if typ in ("int32", "int64"):
        f = float(value)
        if f != int(f):
            raise ValueError(f"not an integer: {value!r}")
        return int(f)
    if typ == "double":
        return float(value)
    raise ValueError(f"unknown type {typ}")


def to_text(value):
    """Lossless text form of a typed value (used for CSV and extension fields)."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        return repr(value)
    return str(value)


class Tables:
    """Rows of all tables, keyed and typed, with one provenance class per written field."""

    def __init__(self, schema=None, declared=None, strict=False):
        self.schema = schema or load_schema()
        self.declared = {} if strict else dict(declared or {})
        self.suppressed = sorted(declared or {}) if strict else []
        self.rows = {t: {} for t in self.schema}
        self.prov = {}      # (table, column) -> {class: rule_or_basis}
        self.warnings = []

    # -- writing -------------------------------------------------------------
    def warn(self, msg):
        if msg not in self.warnings:
            self.warnings.append(msg)

    def declared_value(self, table, column):
        d = self.declared.get(f"{table}.{column}")
        return None if d is None else d.get("value")

    def new_row(self, table):
        return {c: None for c in self.schema[table]["types"]}

    def set(self, table, row, column, value, cls, rule=""):
        """Write one field. Empty values are not written and get no provenance entry."""
        assert cls in CLASSES and column in self.schema[table]["types"], (table, column, cls)
        value = cast(value, self.schema[table]["types"][column])
        if value is None:
            return
        row[column] = value
        self.prov.setdefault((table, column), {})[cls] = rule

    def apply_declared(self, table, row):
        """Operator declarations for this table. A declaration replaces a copied or
        derived value; a declaration with value null empties the field."""
        for key in sorted(self.declared):
            t, _, column = key.partition(".")
            if t != table or column not in row:
                continue
            d = self.declared[key]
            if d.get("value") is None:
                row[column] = None
                self.prov.setdefault((table, column), {})["declared"] = "declared empty: " + d.get("basis", "")
            else:
                self.set(table, row, column, d["value"], "declared", d.get("basis", ""))

    def add(self, table, row):
        """Add a row. A second row with the same key must agree with the first, except
        that it may fill fields the first left empty."""
        key = tuple(row[k] for k in self.schema[table]["key"]) or tuple(to_text(row[c]) for c in row)
        old = self.rows[table].get(key)
        if old is None:
            self.rows[table][key] = row
            return row
        for c, v in row.items():
            if old[c] is None:
                old[c] = v
            elif v is not None and v != old[c]:
                self.warn(f"{table} {key}: column {c} has two values ({old[c]!r}, {v!r}); kept the first")
        return old

    # -- reading back --------------------------------------------------------
    def sorted_rows(self, table):
        return [self.rows[table][k] for k in sorted(self.rows[table], key=lambda k: tuple(to_text(x) for x in k))]

    def provenance_rows(self):
        out = []
        for table in sorted(self.schema):
            for column in self.schema[table]["types"]:
                classes = self.prov.get((table, column), {})
                if not classes:
                    note = "declared, suppressed by --strict" if f"{table}.{column}" in self.suppressed else ""
                    out.append({"table": table, "column": column, "class": "empty", "rule_or_basis": note})
                for cls in sorted(classes):
                    out.append({"table": table, "column": column, "class": cls, "rule_or_basis": classes[cls]})
        return out

    def vocabulary_rows(self):
        """Every written value of a vocabulary column, and whether the release has it."""
        out = []
        for table in sorted(self.schema):
            for column, known in sorted(self.schema[table]["vocabulary"].items()):
                seen = sorted({r[column] for r in self.rows[table].values() if r[column] is not None})
                for v in seen:
                    out.append({"table": table, "column": column, "value": v,
                                "in_release": "true" if v in known else "false",
                                "release_values": " | ".join(known)})
        return out


def write_csv(path, columns, rows):
    with open(path, "w", newline="\n", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(columns)
        for r in rows:
            w.writerow([to_text(r.get(c)) for c in columns])
    return len(rows)


def write_parquet(path, types, rows):
    import pyarrow as pa
    import pyarrow.parquet as pq
    arrow = {"string": pa.string(), "bool": pa.bool_(), "int32": pa.int32(),
             "int64": pa.int64(), "double": pa.float64()}
    table = pa.table({c: pa.array([r.get(c) for r in rows], type=arrow[t]) for c, t in types.items()})
    pq.write_table(table, path, compression="zstd", write_statistics=True)


def write_tables(tables, out, parquet=True):
    """Write every table as CSV (and typed parquet), the provenance and vocabulary
    reports, and CHECKSUMS.txt. Returns the row counts."""
    out = pathlib.Path(out)
    out.mkdir(parents=True, exist_ok=True)
    counts = {}
    for name in sorted(tables.schema):
        types = tables.schema[name]["types"]
        rows = tables.sorted_rows(name)
        if name == "paper_usage":       # census aggregate, never produced by conversion
            continue
        counts[name] = write_csv(out / f"{name}.csv", list(types), rows)
        if parquet:
            (out / "parquet").mkdir(exist_ok=True)
            write_parquet(out / "parquet" / f"{name}.parquet", types, rows)
    write_csv(out / "FIELD_PROVENANCE.csv", ["table", "column", "class", "rule_or_basis"],
              [r for r in tables.provenance_rows() if r["table"] != "paper_usage"])
    write_csv(out / "VOCABULARY_CHECK.csv", ["table", "column", "value", "in_release", "release_values"],
              tables.vocabulary_rows())
    (out / "WARNINGS.txt").write_text("".join(w + "\n" for w in tables.warnings), encoding="utf-8")
    lines = [f"{sha256_file(p)}  {p.name}\n" for p in sorted(out.glob("*.csv")) + [out / "WARNINGS.txt"]]
    (out / "CHECKSUMS.txt").write_text("".join(lines))
    return counts


def read_csv_table(path, types):
    with open(path, newline="", encoding="utf-8") as fh:
        return [{c: cast(v, types[c]) for c, v in row.items()} for row in csv.DictReader(fh)]
