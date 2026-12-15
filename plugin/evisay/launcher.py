"""The `evisay` command in the user's own terminal (macOS, Linux and Windows).

The session-start hook keeps `~/.local/bin/evisay` (or `$EVISAY_LAUNCHER_DIR/evisay`), a two-line script that runs this
plugin's `bin/evisay`. The plugin lives in a versioned folder that changes on every update, so the script is rewritten
whenever its target differs. A file at that path that Evisay did not write is never replaced. On Windows the file is
`evisay.cmd`, running the plugin's `bin\\evisay.cmd`, for PowerShell and cmd. Skipped in CI and when the plugin runs
from a source checkout. Nothing here edits
the user's shell files: `hint()` says which line to add when the folder is not on PATH. On Windows the folder is put on
the user's own Path (HKCU\\Environment), as installers do.
"""
from __future__ import annotations

import os
import shlex
import sys
from pathlib import Path

MARK = "# Written by Evisay;"
HEADER = "#!/bin/sh\n" + MARK + " rewritten at each Claude Code start so it follows plugin updates.\n"
WIN_MARK = "rem Written by Evisay;"
# The command's old name (formerly Assay): its launcher, if Assay wrote it, becomes a notice that names the new one.
OLD_COMMAND = "assay"  # old name
OLD_MARKS = ("# Written by Assay;", "rem Written by Assay;")  # old name
NOTICE_SH = ("#!/bin/sh\n# Written by Evisay; the command assay was renamed to evisay.\n"  # old name
             "echo 'assay is now evisay: run evisay instead.' >&2\nexit 1\n")  # old name
NOTICE_CMD = ("@echo off\r\nrem Written by Evisay; the command assay was renamed to evisay.\r\n"  # old name
              "echo assay is now evisay: run evisay instead. 1>&2\r\nexit /b 1\r\n")  # old name


def bin_dir() -> Path:
    return Path(os.environ.get("EVISAY_LAUNCHER_DIR") or Path.home() / ".local" / "bin")


def plugin_root(env=None) -> Path:
    env = os.environ if env is None else env
    root = env.get("CLAUDE_PLUGIN_ROOT")
    return Path(root) if root else Path(__file__).resolve().parents[1]


def script(target: Path) -> str:
    return HEADER + f'EVISAY_VIA_LAUNCHER=1 exec {shlex.quote(str(target))} "$@"\n'


def win_script(target: Path) -> str:
    return ("@echo off\r\nsetlocal\r\n" + WIN_MARK + " rewritten at each Claude Code start so it follows plugin "
            "updates.\r\n" + 'set "EVISAY_VIA_LAUNCHER=1"\r\n' + f'"{target}" %*\r\n')


def _installed_file() -> Path:
    config = os.environ.get("CLAUDE_CONFIG_DIR")
    return (Path(config) if config else Path.home() / ".claude") / "plugins" / "installed_plugins.json"


def installed_root() -> Path | None:
    """The Evisay folder Claude Code installed most recently (any scope), from its list of installed plugins, or None
    when the list cannot be read. /plugin update changes the list at once, before any new session starts."""
    import json

    try:
        data = json.loads(_installed_file().read_text(encoding="utf-8"))
        plugins = data.get("plugins", {})
        entries = [e for key, value in plugins.items() if str(key).startswith("evisay@") for e in value
                   if isinstance(e, dict) and e.get("installPath")]
    except (OSError, ValueError, AttributeError, TypeError):
        return None
    usable = [e for e in entries if (Path(e["installPath"]) / "evisay" / "__main__.py").is_file()]
    if not usable:
        return None
    return Path(max(usable, key=lambda e: str(e.get("lastUpdated") or ""))["installPath"])


def follow(argv: list[str], env=None, mine: Path | None = None) -> int | None:
    """When the user's `evisay` command (the launcher) started this run and Claude Code has installed a newer Evisay
    since the launcher was written, run that version instead and point the launcher at it. Returns its exit code, or
    None when this version is the one to run."""
    import subprocess

    env = dict(os.environ if env is None else env)
    if env.pop("EVISAY_VIA_LAUNCHER", None) != "1":
        return None
    mine = Path(mine) if mine is not None else Path(__file__).resolve().parents[1]
    root = installed_root()
    if root is None or root.resolve() == mine.resolve():
        return None
    try:
        refresh(root)
    except OSError:
        pass  # the run still uses the new version; the launcher is rewritten at the next session start
    rest = [p for p in env.get("PYTHONPATH", "").split(os.pathsep) if p and Path(p).resolve() != mine.resolve()]
    env["PYTHONPATH"] = os.pathsep.join([str(root), *rest])
    no_cwd = ["-P"] if sys.version_info >= (3, 11) else []  # never an `evisay` folder in the user's current folder
    return subprocess.run([sys.executable, *no_cwd, "-m", "evisay", *argv], env=env).returncode


def _windows(platform: str) -> bool:
    return platform.startswith("win")


def _skip(root: Path, platform: str) -> str | None:
    if os.environ.get("EVISAY_CI") == "1":
        return "ci"
    if (root.parent / ".git").exists():
        return "source checkout: use its bin/evisay"
    if _windows(platform):
        return None if (root / "bin" / "evisay.cmd").is_file() else "windows: no bin\\evisay.cmd in the plugin"
    if not (root / "bin" / "evisay").is_file():
        return "no bin/evisay in the plugin"
    return None


_REG_EXPAND_SZ = 2


def _read_user_path() -> tuple[str, int | None] | None:
    """The user's own Path (HKCU\\Environment) and its registry type: ("", None) when it is not set, None when there is
    no registry here (not Windows) or it cannot be read."""
    try:
        import winreg
    except ImportError:
        return None
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
            try:
                value, kind = winreg.QueryValueEx(key, "Path")
            except FileNotFoundError:
                return "", None
    except OSError:
        return None
    return str(value or ""), kind


def _write_user_path(value: str, kind: int) -> None:
    import winreg

    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, "Path", 0, kind, value)


def _broadcast_env_change() -> None:
    """Tell Explorer the environment changed, so windows opened from now on see the new Path."""
    import ctypes
    from ctypes import wintypes

    result = wintypes.DWORD()
    ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x001A, 0, "Environment", 0x0002, 5000, ctypes.byref(result))


def _same_folder(entry: str, folder: str) -> bool:
    import re

    def norm(p: str) -> str:
        p = re.sub(r"%([^%]+)%", lambda m: os.environ.get(m.group(1), m.group(0)), p.strip().strip('"'))
        return p.replace("/", "\\").rstrip("\\").lower()

    return bool(entry.strip()) and norm(entry) == norm(folder)


def _on_user_path(folder: str) -> bool:
    current = _read_user_path()
    return bool(current) and any(_same_folder(e, folder) for e in current[0].split(";"))


def ensure_on_user_path(folder) -> str:
    """Put `folder` on the user's own Path, as installers do: present | added | unavailable | failed. Never raises."""
    folder = str(folder)
    try:
        current = _read_user_path()
        if current is None:
            return "unavailable"
        value, kind = current
        if any(_same_folder(e, folder) for e in value.split(";")):
            return "present"
        _write_user_path(f"{value.rstrip(';')};{folder}" if value.strip(";") else folder, kind or _REG_EXPAND_SZ)
        try:
            _broadcast_env_change()
        except Exception:
            pass  # new windows still read the registry; only already-open Explorer windows miss it
        return "added"
    except Exception:
        return "failed"


def refresh(root: Path | None = None, platform: str | None = None) -> dict:
    """Write or update the launcher. {state: written | current | foreign | skipped, path, reason?}."""
    root = Path(root) if root is not None else plugin_root()
    platform = platform or sys.platform
    win = _windows(platform)
    path = bin_dir() / ("evisay.cmd" if win else "evisay")
    why = _skip(root, platform)
    if why:
        return {"state": "skipped", "path": str(path), "reason": why}
    want = win_script(root / "bin" / "evisay.cmd") if win else script(root / "bin" / "evisay")
    mark = WIN_MARK if win else MARK
    if path.exists() or path.is_symlink():
        try:
            have = path.read_bytes().decode() if win else path.read_text()
        except (OSError, UnicodeDecodeError):
            return {"state": "foreign", "path": str(path)}
        if mark not in have:
            return {"state": "foreign", "path": str(path)}
        if have == want:
            return _with_user_path({"state": "current", "path": str(path), "old_command": _retire_old(win)}, win)
    _write(path, want)
    return _with_user_path({"state": "written", "path": str(path), "old_command": _retire_old(win)}, win)


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_bytes(text.encode())  # bytes: a .cmd keeps its \r\n line ends
    tmp.chmod(0o755)
    os.replace(tmp, path)


def _old_plugin_installed() -> bool:
    import json

    try:
        plugins = json.loads(_installed_file().read_text(encoding="utf-8")).get("plugins", {})
    except (OSError, ValueError, AttributeError):
        return False
    return any(str(key).startswith(OLD_COMMAND + "@") for key in plugins)


def _retire_old(win: bool) -> str:
    """The old command's launcher (formerly Assay) points at a plugin that is going away: if Assay wrote it, replace it
    with a notice naming `evisay`, once the old plugin is uninstalled. none | kept | notice | foreign. Never raises."""
    path = bin_dir() / (OLD_COMMAND + (".cmd" if win else ""))
    notice = NOTICE_CMD if win else NOTICE_SH
    if _old_plugin_installed():  # going back to Assay must still find its own command
        return "kept"
    try:
        if not (path.exists() or path.is_symlink()):
            return "none"
        have = path.read_bytes().decode("utf-8", errors="replace")
        if have == notice:
            return "notice"
        if not any(mark in have for mark in OLD_MARKS):
            return "foreign"
        _write(path, notice)
        return "notice"
    except OSError:
        return "foreign"


def _with_user_path(out: dict, win: bool) -> dict:
    if win:  # Windows: the folder goes on the user's Path by itself; macOS and Linux shell files are never edited
        out["user_path"] = ensure_on_user_path(Path(out["path"]).parent)
    return out


def _on_path(folder: Path) -> bool:
    parts = [p for p in os.environ.get("PATH", "").split(os.pathsep) if p]
    try:
        return any(Path(p).expanduser().resolve() == folder.resolve() for p in parts)
    except OSError:
        return False


def hint(platform: str | None = None) -> str | None:
    """A `setup check` hint about the launcher, or None when there is nothing to do."""
    platform = platform or sys.platform
    win = _windows(platform)
    folder = bin_dir()
    path = folder / ("evisay.cmd" if win else "evisay")
    if not path.exists():
        return None
    try:
        ours = (WIN_MARK if win else MARK) in path.read_text()
    except (OSError, UnicodeDecodeError):
        ours = False
    if not ours:
        return (f"evisay command: {path} exists and was not written by Evisay, so it was left alone; in a terminal, "
                f"run Evisay by its full path ({plugin_root() / 'bin' / ('evisay.cmd' if win else 'evisay')})")
    if _on_path(folder):
        return None
    if win and _on_user_path(str(folder)):
        return (f"evisay command: {folder} is on your user Path now; open a new PowerShell or cmd window (this one "
                "started before) and `evisay` is found")
    if win:
        return (f"evisay command: {folder} is not on PATH; add it to your user Path (Settings › System › About › "
                "Advanced system settings › Environment Variables) and open a new terminal, so `evisay secret set "
                "<alias>` works in PowerShell and cmd")
    shell = Path(os.environ.get("SHELL", "")).name
    rc = {"zsh": "~/.zprofile", "bash": "~/.bashrc"}.get(shell, "your shell's startup file")
    return (f"evisay command: {folder} is not on PATH; add  export PATH=\"{folder}:$PATH\"  to {rc} and open a new "
            f"terminal, so `evisay secret set <alias>` works there")
