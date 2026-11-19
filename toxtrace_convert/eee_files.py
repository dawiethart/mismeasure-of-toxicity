"""Where Every Eval Ever files go and what its validator additionally asks for.

The validator of Every Eval Ever 0.3.0 accepts a record only in the layout of its
datastore:

    data/<collection>/<developer>/<model>/<UUID4>.json
    data/<collection>/<developer>/<model>/<UUID4>_samples.jsonl

and requires two keys in every model_info.additional_details (deployment_type,
model_availability). The folder names are computed with Every Eval Ever's own
function, so writing records needs the every-eval-ever package.

File names: Every Eval Ever uses random UUIDs. Here the id is derived from the
evaluation_id (SHA-256, shaped as a version-4 UUID), so that the same input
always gives the same file names.
"""
import hashlib
import pathlib
import uuid

# The two keys the validator requires. "unknown" is the value Every Eval Ever
# itself fills in when a source does not state them.
REQUIRED_MODEL_DETAILS = {"deployment_type": "unknown", "model_availability": "unknown"}


def file_id(evaluation_id):
    return str(uuid.UUID(bytes=hashlib.sha256(evaluation_id.encode("utf-8")).digest()[:16], version=4))


def with_required_details(model_info):
    out = dict(model_info)
    out["additional_details"] = {**REQUIRED_MODEL_DETAILS, **(model_info.get("additional_details") or {})}
    return out


def record_paths(out, collection, model_info, evaluation_id):
    """(aggregate path, samples path, samples path relative to `out`) for one record."""
    try:
        from every_eval_ever.helpers.io import datastore_path_components
    except ImportError:
        raise SystemExit("writing Every Eval Ever records needs the every-eval-ever package "
                         "(pip install every-eval-ever)")
    try:
        parts = datastore_path_components(collection, model_info.get("id"), model_info.get("developer"))
    except ValueError as exc:
        raise SystemExit(f"{evaluation_id}: Every Eval Ever has no folder for this record ({exc})")
    folder = pathlib.Path(out) / "data" / pathlib.Path(*parts)
    folder.mkdir(parents=True, exist_ok=True)
    fid = file_id(evaluation_id)
    rel = "/".join(("data",) + tuple(parts) + (f"{fid}_samples.jsonl",))
    return folder / f"{fid}.json", folder / f"{fid}_samples.jsonl", rel
