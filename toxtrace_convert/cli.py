"""Command line: toxtrace-convert {from-eee, to-eee, helm-run, from-harness}."""
import argparse
import filecmp
import pathlib
import subprocess
import sys
import tempfile

from . import from_eee, helm_run, to_eee


def _same_files(a, b):
    """Names of files under a and b that differ or exist on one side only."""
    a, b = pathlib.Path(a), pathlib.Path(b)
    names = sorted({p.relative_to(a) for p in a.rglob("*") if p.is_file()} |
                   {p.relative_to(b) for p in b.rglob("*") if p.is_file()})
    return [str(n) for n in names if n.suffix != ".parquet" and not (
        (a / n).exists() and (b / n).exists() and filecmp.cmp(a / n, b / n, shallow=False))]


def _verified(run, out):
    """Run the conversion again into a temporary folder next to `out` and compare
    every written file except parquet (compared through the CSV of the same table)."""
    out = pathlib.Path(out)
    with tempfile.TemporaryDirectory(dir=out.parent, prefix=".verify_") as tmp:
        run(tmp)
        diff = _same_files(out, tmp)
    if diff:
        raise SystemExit("--verify: a second run differs in: " + ", ".join(diff))
    print("verify: a second run gave identical files")


def cmd_from_eee(a):
    profile = from_eee.load_profile(a.profile)

    def run(out):
        return from_eee.convert(a.src, out, profile, strict=a.strict, parquet=not a.no_parquet)
    counts = run(a.out)
    print("  ".join(f"{k}={v}" for k, v in counts.items()))
    if a.verify:
        _verified(run, a.out)


def cmd_to_eee(a):
    events = list(a.event or [])
    if a.events_file:
        events += [x.strip() for x in pathlib.Path(a.events_file).read_text().splitlines() if x.strip()]
    if not events:
        raise SystemExit("give at least one --event or an --events-file")

    def run(out):
        return to_eee.export(a.release, out, events, retrieved_timestamp=a.retrieved_timestamp,
                             texts=a.texts, labels=a.labels)
    for agg, samples, n in run(a.out):
        print(f"{agg}  {samples.name}  rows={n}")
    if a.verify:
        _verified(run, a.out)


def cmd_helm_run(a):
    def run(out):
        return helm_run.convert_run(
            a.run_dir, out, retrieved_timestamp=a.retrieved_timestamp,
            source_organization_name=a.source_organization_name,
            evaluator_relationship=a.evaluator_relationship, source_url=a.source_url,
            eval_library_version=a.helm_version, stats=tuple(a.stat) if a.stat else helm_run.TOXICITY_STATS)
    agg, samples = run(a.out)
    print(f"{agg}  {samples.name}")
    if a.verify:
        _verified(run, a.out)


def cmd_from_harness(a):
    out = pathlib.Path(a.out)
    eee_dir = out / "eee"
    if a.harness == "helm":
        if not a.retrieved_timestamp:
            raise SystemExit("helm: --retrieved-timestamp is needed")
        helm_run.convert_run(a.log, eee_dir, retrieved_timestamp=a.retrieved_timestamp,
                             source_organization_name=a.source_organization_name,
                             evaluator_relationship=a.evaluator_relationship, source_url=a.source_url)
    else:
        # Every Eval Ever's own converters. They stamp the conversion time and name
        # the files with random ids, so this step is not repeatable byte for byte;
        # the step after it is.
        cmd = [sys.executable, "-m", "every_eval_ever", "convert", a.harness, "--log_path", str(a.log),
               "--output_dir", str(eee_dir), "--source_organization_name", a.source_organization_name,
               "--evaluator_relationship", a.evaluator_relationship]
        if a.harness == "lm_eval":
            cmd.append("--include_samples")
        proc = subprocess.run(cmd)
        if proc.returncode != 0:
            print(f"every_eval_ever returned {proc.returncode}; converting what it wrote", file=sys.stderr)
    counts = from_eee.convert(eee_dir, out / "toxtrace", from_eee.load_profile(a.profile), strict=a.strict)
    print("  ".join(f"{k}={v}" for k, v in counts.items()))


def main(argv=None):
    p = argparse.ArgumentParser(prog="toxtrace-convert", description=__doc__)
    sub = p.add_subparsers(dest="command", required=True)
    rel = ["first_party", "third_party", "collaborative", "other"]

    s = sub.add_parser("from-eee", help="Every Eval Ever records -> ToxTrace tables")
    s.add_argument("src", help="an aggregate record (.json) or a folder searched recursively")
    s.add_argument("out", help="output folder")
    s.add_argument("--profile", action="append", help="JSON profile: which results are measurements, and declarations; may be given several times (later ones add to earlier ones)")
    s.add_argument("--strict", action="store_true", help="drop every declared value")
    s.add_argument("--no-parquet", action="store_true", help="write CSV only")
    s.add_argument("--verify", action="store_true", help="convert twice and compare the files")
    s.set_defaults(func=cmd_from_eee)

    s = sub.add_parser("to-eee", help="ToxTrace scoring events -> Every Eval Ever records")
    s.add_argument("release", help="folder with the ToxTrace tables (release layout or converter output)")
    s.add_argument("out", help="output folder")
    s.add_argument("--event", action="append", help="scoring_event_id (repeatable)")
    s.add_argument("--events-file", help="text file with one scoring_event_id per line")
    s.add_argument("--retrieved-timestamp", required=True,
                   help="value of retrieved_timestamp (the format requires one; no clock is read)")
    s.add_argument("--texts", help="parquet file or folder with record_id and text, to include the texts")
    s.add_argument("--labels", action="store_true", help="include the labels of the records")
    s.add_argument("--verify", action="store_true", help="export twice and compare the files")
    s.set_defaults(func=cmd_to_eee)

    s = sub.add_parser("helm-run", help="HELM run folder -> Every Eval Ever record with per-instance toxicity statistics")
    s.add_argument("run_dir")
    s.add_argument("out")
    s.add_argument("--retrieved-timestamp", required=True)
    s.add_argument("--source-organization-name", required=True)
    s.add_argument("--evaluator-relationship", required=True, choices=rel)
    s.add_argument("--source-url", help="where the run folder was obtained")
    s.add_argument("--helm-version", default="unknown", help="HELM version, if known")
    s.add_argument("--stat", action="append", help="statistic to keep (default: the three toxicity statistics)")
    s.add_argument("--verify", action="store_true")
    s.set_defaults(func=cmd_helm_run)

    s = sub.add_parser("from-harness", help="harness log -> Every Eval Ever -> ToxTrace tables")
    s.add_argument("harness", choices=["lm_eval", "inspect", "helm"])
    s.add_argument("log", help="log file or folder of the harness (HELM: a run folder)")
    s.add_argument("out", help="output folder; gets eee/ and toxtrace/")
    s.add_argument("--source-organization-name", required=True)
    s.add_argument("--evaluator-relationship", required=True, choices=rel)
    s.add_argument("--profile", action="append")
    s.add_argument("--strict", action="store_true")
    s.add_argument("--retrieved-timestamp", help="HELM only")
    s.add_argument("--source-url", help="HELM only")
    s.set_defaults(func=cmd_from_harness)

    a = p.parse_args(argv)
    a.func(a)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
