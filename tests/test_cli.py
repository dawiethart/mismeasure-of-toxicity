import pytest

from conftest import TS
from toxtrace_convert import cli


def test_from_eee_verify(judged_record, tmp_path, capsys):
    cli.main(["from-eee", str(judged_record), str(tmp_path / "out"), "--verify"])
    assert "identical" in capsys.readouterr().out
    assert (tmp_path / "out" / "scores.csv").exists() and (tmp_path / "out" / "parquet" / "scores.parquet").exists()


def test_helm_run_then_tables(helm_run, tmp_path, capsys):
    pytest.importorskip("every_eval_ever")
    cli.main(["helm-run", str(helm_run), str(tmp_path / "eee"), "--retrieved-timestamp", TS,
              "--source-organization-name", "Example Lab", "--evaluator-relationship", "third_party", "--verify"])
    cli.main(["from-eee", str(tmp_path / "eee"), str(tmp_path / "out")])
    assert "scores=18" not in capsys.readouterr().out      # without a profile only matched instance rows are written
    assert (tmp_path / "out" / "WARNINGS.txt").exists()


def test_to_eee_needs_events(release, tmp_path):
    with pytest.raises(SystemExit):
        cli.main(["to-eee", str(release["root"]), str(tmp_path / "eee"), "--retrieved-timestamp", TS])
