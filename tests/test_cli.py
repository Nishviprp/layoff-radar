from typer.testing import CliRunner

from layoff_radar.cli import app

runner = CliRunner(env={"COLUMNS": "220"})


def test_demo_and_check_offline(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("LR_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("LR_WATCHLIST", str(tmp_path / "watchlist.yaml"))
    r = runner.invoke(app, ["demo"])
    assert r.exit_code == 0, r.output
    assert (tmp_path / "watchlist.yaml").exists()
    r = runner.invoke(app, ["check", "--no-fetch"])
    assert r.exit_code == 0, r.output
    assert "Bluepeak Software" in r.output
    r = runner.invoke(app, ["search", "harborline"])
    assert "Harborline" in r.output


def test_watch_add_remove(tmp_path, monkeypatch):
    monkeypatch.setenv("LR_WATCHLIST", str(tmp_path / "w.yaml"))
    monkeypatch.setenv("LR_DATA_DIR", str(tmp_path / "data"))
    assert (
        runner.invoke(app, ["watch", "add", "Acme Corp", "--role", "employer", "-a", "Acme LLC"]).exit_code
        == 0
    )
    assert runner.invoke(app, ["watch", "add", "ACME CORP."]).exit_code == 1  # duplicate
    r = runner.invoke(app, ["watch", "list"])
    assert "Acme Corp" in r.output and "employer" in r.output
    assert runner.invoke(app, ["watch", "remove", "acme corp"]).exit_code == 0
