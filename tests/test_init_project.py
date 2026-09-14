import pytest

from sensei_kumite import init_project
from sensei_kumite.init_project import generate_untitled_name, init_proj, make_unique_dir


def test_generate_untitled_name_skips_existing_names(tmp_path):
    (tmp_path / "Untitled_project_1").mkdir()
    (tmp_path / "Untitled_project_2").mkdir()

    assert generate_untitled_name(tmp_path) == "Untitled_project_3"


def test_make_unique_dir_adds_suffix(tmp_path):
    target = tmp_path / "project"
    target.mkdir()

    assert make_unique_dir(target) == tmp_path / "project_1"


def test_init_proj_creates_only_kumite_structure(tmp_path):
    project_path = init_proj("kumite_project", tmp_path)

    for folder in [
        "profiles",
        "security",
        "security/attacks",
        "security/datasets",
        "security/policies",
        "security/schemas",
        "pricing",
        "output",
    ]:
        assert (project_path / folder).is_dir()

    for user_simulator_folder in ["rules", "types", "personalities"]:
        assert not (project_path / user_simulator_folder).exists()

    assert (project_path / "run.yml").is_file()
    assert (project_path / "security" / "security.yml").is_file()


def test_main_reports_file_system_errors_without_traceback(monkeypatch, capsys):
    def fail() -> None:
        raise PermissionError("project directory is read-only")

    monkeypatch.setattr(init_project, "_run_init_project", fail)

    with pytest.raises(SystemExit) as exit_info:
        init_project.main()

    captured = capsys.readouterr()
    assert exit_info.value.code == 1
    assert captured.err == "Error: Permission denied: project directory is read-only\n"
    assert "Traceback" not in captured.err
