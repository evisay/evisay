import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

PLUGIN = Path(__file__).parents[1]


def _bash():
    """On Windows, `bash` on PATH can be the WSL launcher (System32), which is not Git Bash."""
    if sys.platform == "win32":
        git_bash = Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Git" / "bin" / "bash.exe"
        if git_bash.exists():
            return str(git_bash)
    return shutil.which("bash")


@pytest.mark.skipif(not _bash(), reason="needs bash (Git Bash on Windows)")
def test_bin_evisay_runs_the_cli(tmp_path):
    out = subprocess.run([_bash(), str(PLUGIN / "bin" / "evisay"), "tmp", "file", "x"], capture_output=True, text=True,
                         env={**os.environ, "EVISAY_HOME": str(tmp_path),
                              "PATH": os.pathsep.join([os.path.dirname(sys.executable), os.environ.get("PATH", "")])})
    assert out.returncode == 0 and Path(out.stdout.strip()).parent == tmp_path / "tmp"


OLD = ".assay"  # old name: the home folder Assay made


def _stub_python(folder: Path, said: str) -> None:
    py = folder / "venv" / "bin" / "python"
    py.parent.mkdir(parents=True)
    py.write_text(f"#!/bin/sh\necho {said}\n")
    py.chmod(0o755)


@pytest.mark.skipif(not _bash() or sys.platform == "win32", reason="a POSIX stub interpreter")
@pytest.mark.parametrize("make, expect", [
    (lambda h: _stub_python(h / OLD, "old-home"), "old-home"),  # data from before the rename, used in place
    # an empty new folder beside the old name's folder
    (lambda h: (_stub_python(h / OLD, "old-home"), (h / ".evisay").mkdir()), "old-home"),
    (lambda h: (_stub_python(h / OLD, "old-home"), _stub_python(h / ".evisay", "new-home"),
                (h / ".evisay" / "config.yml").write_text("{}")), "new-home"),
])
def test_launcher_finds_the_home_like_the_python_code(tmp_path, make, expect):
    home = tmp_path / "home"
    home.mkdir()
    make(home)
    env = {k: v for k, v in os.environ.items() if k not in ("EVISAY_HOME", "ASSAY_HOME")}  # old name
    out = subprocess.run([_bash(), str(PLUGIN / "bin" / "evisay"), "tmp", "file", "x"], capture_output=True,
                         text=True, env={**env, "HOME": str(home)})
    assert out.stdout.strip() == expect, out.stderr


def test_the_entry_point_adopts_old_variables_before_anything(tmp_path):
    out = subprocess.run([sys.executable, "-c", "import os, runpy, sys; sys.argv = ['evisay', '--help-json']; "
                          "runpy.run_module('evisay', run_name='__main__')"],
                         cwd=PLUGIN, capture_output=True, text=True,
                         env={**os.environ, "ASSAY_HOME": str(tmp_path), "EVISAY_HOME": ""})  # old name
    assert out.returncode == 0, out.stderr


def test_windows_launchers_know_the_old_home():
    for name in ("evisay.cmd", "evisay-setup"):
        text = (PLUGIN / "bin" / name).read_text(encoding="utf-8")
        assert "ASSAY_HOME" in text and ".assay" in text, name  # old name
