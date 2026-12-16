"""The `evisay` command in the user's terminal (macOS/Linux): ~/.local/bin/evisay, kept by the session-start hook."""
import os
import stat
from pathlib import Path

import pytest

from evisay import launcher


@pytest.fixture
def plugin(tmp_path):
    root = tmp_path / "cache" / "evisay" / "evisay" / "abc123"
    (root / "bin").mkdir(parents=True)
    (root / "bin" / "evisay").write_text("#!/bin/sh\n")
    return root


@pytest.fixture
def bin_dir(tmp_path, monkeypatch):
    d = tmp_path / "local-bin"
    monkeypatch.setenv("EVISAY_LAUNCHER_DIR", str(d))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude-config"))  # not this machine's real plugin list
    monkeypatch.delenv("EVISAY_CI", raising=False)
    return d


def test_writes_the_launcher_when_missing(plugin, bin_dir):
    assert launcher.refresh(plugin, platform="darwin")["state"] == "written"
    path = bin_dir / "evisay"
    text = path.read_text()
    assert text.startswith("#!/bin/sh\n")
    assert launcher.MARK in text
    assert str(plugin / "bin" / "evisay") in text
    assert path.stat().st_mode & stat.S_IXUSR


def test_rewrites_it_when_the_plugin_moves(plugin, bin_dir, tmp_path):
    launcher.refresh(plugin, platform="linux")
    newer = tmp_path / "cache" / "evisay" / "evisay" / "def456"
    (newer / "bin").mkdir(parents=True)
    (newer / "bin" / "evisay").write_text("#!/bin/sh\n")
    assert launcher.refresh(newer, platform="linux")["state"] == "written"
    text = (bin_dir / "evisay").read_text()
    assert str(newer / "bin" / "evisay") in text and "abc123" not in text


def test_leaves_it_alone_when_current(plugin, bin_dir):
    launcher.refresh(plugin, platform="darwin")
    before = (bin_dir / "evisay").stat().st_mtime_ns
    assert launcher.refresh(plugin, platform="darwin")["state"] == "current"
    assert (bin_dir / "evisay").stat().st_mtime_ns == before


def test_never_replaces_a_file_evisay_did_not_write(plugin, bin_dir):
    bin_dir.mkdir()
    (bin_dir / "evisay").write_text("#!/bin/sh\necho mine\n")
    assert launcher.refresh(plugin, platform="darwin")["state"] == "foreign"
    assert (bin_dir / "evisay").read_text() == "#!/bin/sh\necho mine\n"


def test_path_with_spaces_and_quotes_is_quoted(tmp_path, bin_dir):
    root = tmp_path / "it's here" / "plugin"
    (root / "bin").mkdir(parents=True)
    (root / "bin" / "evisay").write_text("#!/bin/sh\n")
    launcher.refresh(root, platform="darwin")
    line = (bin_dir / "evisay").read_text().splitlines()[-1]
    assert line.startswith("EVISAY_VIA_LAUNCHER=1 exec ") and line.endswith(' "$@"')
    import shlex

    assert shlex.split(line)[2] == str(root / "bin" / "evisay")


@pytest.mark.parametrize("why, kwargs, env", [
    ("windows", {"platform": "win32"}, {}),
    ("ci", {"platform": "linux"}, {"EVISAY_CI": "1"}),
])
def test_skipped_on_windows_and_in_ci(plugin, bin_dir, monkeypatch, why, kwargs, env):
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    out = launcher.refresh(plugin, **kwargs)
    assert out["state"] == "skipped" and why in out["reason"]
    assert not (bin_dir / "evisay").exists()


def test_skipped_for_a_dev_checkout(tmp_path, bin_dir):
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    root = repo / "plugin"
    (root / "bin").mkdir(parents=True)
    (root / "bin" / "evisay").write_text("#!/bin/sh\n")
    out = launcher.refresh(root, platform="darwin")
    assert out["state"] == "skipped" and "checkout" in out["reason"]
    assert not (bin_dir / "evisay").exists()


def test_skipped_without_the_plugin_script(tmp_path, bin_dir):
    out = launcher.refresh(tmp_path / "nowhere", platform="darwin")
    assert out["state"] == "skipped"
    assert not (bin_dir / "evisay").exists()


def test_path_hint_when_the_folder_is_not_on_path(plugin, bin_dir, monkeypatch):
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    monkeypatch.setenv("SHELL", "/bin/zsh")
    launcher.refresh(plugin, platform="darwin")
    hint = launcher.hint(platform="darwin")
    assert hint and str(bin_dir) in hint and "~/.zprofile" in hint


def test_bash_hint_names_bashrc(plugin, bin_dir, monkeypatch):
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    monkeypatch.setenv("SHELL", "/bin/bash")
    launcher.refresh(plugin, platform="linux")
    assert "~/.bashrc" in launcher.hint(platform="linux")


def test_no_hint_when_on_path(plugin, bin_dir, monkeypatch):
    monkeypatch.setenv("PATH", f"/usr/bin{os.pathsep}{bin_dir}")
    launcher.refresh(plugin, platform="darwin")
    assert launcher.hint(platform="darwin") is None


def test_no_hint_without_a_launcher(bin_dir, monkeypatch):
    monkeypatch.setenv("PATH", "/usr/bin")
    assert launcher.hint(platform="darwin") is None


def test_hint_for_a_foreign_file(plugin, bin_dir, monkeypatch):
    bin_dir.mkdir()
    (bin_dir / "evisay").write_text("#!/bin/sh\necho mine\n")
    monkeypatch.setenv("PATH", f"/usr/bin{os.pathsep}{bin_dir}")
    hint = launcher.hint(platform="darwin")
    assert hint and "not written by Evisay" in hint


def test_session_start_writes_the_launcher(plugin, bin_dir, monkeypatch):
    from evisay import hooks, plugin_config

    monkeypatch.setattr(plugin_config, "_spawn_setup", lambda log: None)
    monkeypatch.setattr(launcher, "plugin_root", lambda env=None: plugin)
    monkeypatch.setattr(launcher.sys, "platform", "darwin")
    hooks.session_start({})
    assert (bin_dir / "evisay").exists()


def test_session_start_survives_a_launcher_error(bin_dir, monkeypatch):
    from evisay import hooks, plugin_config

    monkeypatch.setattr(plugin_config, "_spawn_setup", lambda log: None)

    def boom(*a, **k):
        raise OSError("read-only")

    monkeypatch.setattr(launcher, "refresh", boom)
    assert isinstance(hooks.session_start({}), str)


def test_setup_check_gives_the_path_hint(run_cli, plugin, bin_dir, monkeypatch):
    monkeypatch.setenv("PATH", os.environ.get("PATH", "").replace(str(bin_dir), ""))
    monkeypatch.setattr(launcher.sys, "platform", "darwin")
    launcher.refresh(plugin, platform="darwin")
    out = run_cli("setup", "check")
    assert any(str(bin_dir) in h for h in out["hints"])


def test_tests_never_touch_the_real_home_folder():
    assert Path(os.environ["EVISAY_LAUNCHER_DIR"]) != Path.home() / ".local" / "bin"


def test_setup_tells_users_to_use_their_terminal():
    root = Path(__file__).resolve().parents[2]
    setup = (root / "plugin/skills/setup/SKILL.md").read_text()
    assert '! "${CLAUDE_PLUGIN_ROOT}/bin/evisay" secret set' not in setup
    assert "in their own terminal" in setup and "evisay secret set <alias>" in setup
    install = (root / "docs" / "install.md").read_text()  # the launcher's path is documented in the install page
    assert "~/.local/bin/evisay" in install


# --- Windows: %USERPROFILE%\.local\bin\evisay.cmd runs the plugin's bin\evisay.cmd ------------------------------------

@pytest.fixture
def win_plugin(plugin):
    (plugin / "bin" / "evisay.cmd").write_bytes(b"@echo off\r\n")
    return plugin


def test_windows_writes_a_cmd_launcher(win_plugin, bin_dir):
    out = launcher.refresh(win_plugin, platform="win32")
    assert out["state"] == "written" and out["path"].endswith("evisay.cmd")
    data = (bin_dir / "evisay.cmd").read_bytes()
    assert data.startswith(b"@echo off\r\n") and b"\n" not in data.replace(b"\r\n", b"")
    text = data.decode()
    assert launcher.WIN_MARK in text and f'"{win_plugin / "bin" / "evisay.cmd"}" %*' in text
    assert not (bin_dir / "evisay").exists()


def test_windows_rewrites_current_and_foreign_like_posix(win_plugin, bin_dir, tmp_path):
    launcher.refresh(win_plugin, platform="win32")
    assert launcher.refresh(win_plugin, platform="win32")["state"] == "current"
    newer = tmp_path / "cache" / "evisay" / "evisay" / "def456"
    (newer / "bin").mkdir(parents=True)
    (newer / "bin" / "evisay.cmd").write_bytes(b"@echo off\r\n")
    assert launcher.refresh(newer, platform="win32")["state"] == "written"
    assert "def456" in (bin_dir / "evisay.cmd").read_text()
    (bin_dir / "evisay.cmd").write_text("@echo off\r\necho mine\r\n")
    assert launcher.refresh(newer, platform="win32")["state"] == "foreign"


def test_windows_without_evisay_cmd_is_skipped(plugin, bin_dir):
    assert launcher.refresh(plugin, platform="win32")["state"] == "skipped"


def test_windows_hint_when_not_on_path(win_plugin, bin_dir, monkeypatch):
    launcher.refresh(win_plugin, platform="win32")
    monkeypatch.setenv("PATH", "/usr/bin")
    hint = launcher.hint(platform="win32")
    assert hint and str(bin_dir) in hint and "Environment Variables" in hint
    monkeypatch.setenv("PATH", str(bin_dir))
    assert launcher.hint(platform="win32") is None


# ---- the old command's launcher (old name: assay) ----

OLD_SH = ("#!/bin/sh\n# Written by Assay; rewritten at each Claude Code start so it follows plugin updates.\n"  # old name
          "ASSAY_VIA_LAUNCHER=1 exec /x/cache/assay/assay/abc/bin/assay \"$@\"\n")  # old name
OLD_CMD = ("@echo off\r\nsetlocal\r\nrem Written by Assay; rewritten at each Claude Code start so it follows plugin "  # old name
           "updates.\r\nset \"ASSAY_VIA_LAUNCHER=1\"\r\n\"C:\\x\\bin\\assay.cmd\" %*\r\n")  # old name


def test_evisay_launcher_is_installed(plugin, bin_dir):
    assert launcher.refresh(plugin, platform="linux")["state"] == "written"
    assert (bin_dir / "evisay").exists()


def test_old_launcher_becomes_a_notice_only_if_it_is_ours(plugin, bin_dir):
    bin_dir.mkdir()
    old = bin_dir / launcher.OLD_COMMAND
    old.write_text(OLD_SH)
    out = launcher.refresh(plugin, platform="linux")
    assert out["old_command"] == "notice"
    text = old.read_text()
    assert "assay is now evisay: run evisay instead." in text and "exit 1" in text and "exec" not in text  # old name
    assert old.stat().st_mode & stat.S_IXUSR
    assert launcher.refresh(plugin, platform="linux")["old_command"] == "notice"  # stays a notice, written once
    mine = "#!/bin/sh\necho my own assay tool\n"  # old name: a user's own script by that name
    old.write_text(mine)
    assert launcher.refresh(plugin, platform="linux")["old_command"] == "foreign" and old.read_text() == mine
    old.unlink()
    assert launcher.refresh(plugin, platform="linux")["old_command"] == "none" and not old.exists()


def test_windows_old_launcher_becomes_a_notice(plugin, bin_dir, monkeypatch):
    (plugin / "bin" / "evisay.cmd").write_text("@echo off\r\n")
    monkeypatch.setattr(launcher, "ensure_on_user_path", lambda folder: "present")
    bin_dir.mkdir()
    old = bin_dir / (launcher.OLD_COMMAND + ".cmd")
    old.write_bytes(OLD_CMD.encode())
    assert launcher.refresh(plugin, platform="win32")["old_command"] == "notice"
    data = old.read_bytes()
    assert b"assay is now evisay: run evisay instead." in data and b"\r\n" in data and b"exit /b 1" in data  # old name


def test_old_launcher_is_left_while_the_old_plugin_is_installed(plugin, bin_dir, tmp_path, monkeypatch):
    """Going back to the old plugin must find its own command (old name): the notice comes once it is gone."""
    import json

    config = tmp_path / "claude"
    (config / "plugins").mkdir(parents=True)
    listed = config / "plugins" / "installed_plugins.json"
    listed.write_text(json.dumps({"version": 2, "plugins": {"assay@assay": [{"installPath": "/x"}]}}))  # old name
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(config))
    bin_dir.mkdir()
    old = bin_dir / launcher.OLD_COMMAND
    old.write_text(OLD_SH)
    assert launcher.refresh(plugin, platform="linux")["old_command"] == "kept"
    assert old.read_text() == OLD_SH
    listed.write_text(json.dumps({"version": 2, "plugins": {"evisay@evisay": [{"installPath": "/y"}]}}))
    assert launcher.refresh(plugin, platform="linux")["old_command"] == "notice"
