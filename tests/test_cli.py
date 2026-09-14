import pytest

from sensei_kumite import cli
from sensei_kumite.cli import _load_yaml_arguments, parse_kumite_arguments


def test_load_yaml_arguments_normalizes_keys(tmp_path):
    (tmp_path / "run.yml").write_text(
        "technology: taskyto\nconnector-params: base_url=http://localhost,port=5000\n",
        encoding="utf-8",
    )

    args = _load_yaml_arguments(str(tmp_path))

    assert args["project_path"] == str(tmp_path)
    assert args["technology"] == "taskyto"
    assert args["connector_params"] == "base_url=http://localhost,port=5000"


def test_load_yaml_arguments_requires_run_file(tmp_path):
    with pytest.raises(FileNotFoundError):
        _load_yaml_arguments(str(tmp_path))


def test_parse_kumite_arguments_reads_project_yaml(tmp_path):
    (tmp_path / "run.yml").write_text("security:\n  config: security/security.yml\n", encoding="utf-8")

    args = parse_kumite_arguments(["--run-from-yaml", str(tmp_path), "--describe-custom-attacks"])

    assert args.project_path == str(tmp_path)
    assert args.describe_custom_attacks == ""


def test_main_reports_unexpected_errors_without_traceback(monkeypatch, capsys):
    def fail() -> None:
        raise RuntimeError("provider unavailable")

    monkeypatch.setattr(cli, "_run_kumite", fail)

    with pytest.raises(SystemExit) as exit_info:
        cli.main()

    captured = capsys.readouterr()
    assert exit_info.value.code == 1
    assert captured.err == "Error: Unexpected error (RuntimeError): provider unavailable\n"
    assert "Traceback" not in captured.err


def test_main_reports_keyboard_interrupt_without_traceback(monkeypatch, capsys):
    def interrupt() -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "_run_kumite", interrupt)

    with pytest.raises(SystemExit) as exit_info:
        cli.main()

    captured = capsys.readouterr()
    assert exit_info.value.code == 130
    assert captured.err == "Operation cancelled by the user.\n"
    assert "Traceback" not in captured.err
