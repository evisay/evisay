"""docs/cli.md, written from the commands' own definitions so it cannot drift from them.

Regenerate after changing a command: `python -m evisay.cli_reference > ../docs/cli.md` (from plugin/); a test fails
while the file is out of date.
"""
from __future__ import annotations

import argparse

from evisay import cli

INTRO = """# Command reference

Every `evisay` command, by group. This page is generated from the commands themselves
(`python -m evisay.cli_reference > ../docs/cli.md`, from `plugin/`), so it always matches the installed version.

Most of the time you don't type these: you talk to Evisay in Claude Code and it runs them. They are here for when
you want to check or do something yourself. A few are yours only (switching databases, restore, delete, approvals):
a helper agent is refused them. `evisay <group> <command> --help` shows the same for one command in the terminal.

Every command prints one line of JSON: `{"ok": true, ...}` or `{"ok": false, "error": {...}}`.
"""


def _choices(kwargs: dict) -> str | None:
    c = kwargs.get("choices")
    return "{" + "|".join(str(x) for x in c) + "}" if c else None


def _positional(flag: str, kwargs: dict) -> str:
    name = _choices(kwargs) or f"<{kwargs.get('metavar') or flag}>"
    nargs = kwargs.get("nargs")
    if nargs == "?":
        return f"[{name}]"
    if nargs == "*":
        return f"[{name}…]"
    if nargs == "+":
        return f"{name}…"
    return name


def _optional(flags: tuple, kwargs: dict) -> str:
    flag = max(flags, key=len)
    action = kwargs.get("action")
    if action in ("store_true", "store_false", "count"):
        text = flag
    else:
        value = _choices(kwargs) or f"<{kwargs.get('metavar') or flag.lstrip('-').replace('-', '_')}>"
        text = f"{flag} {value}"
        if kwargs.get("nargs") in ("*", "+"):
            text += "…"
    if action == "append":
        text += " (repeatable)"
    return text if kwargs.get("required") else f"[{text}]"


def usage(cmd) -> str:
    parts = ["evisay", cmd.group] + ([cmd.name] if cmd.name else [])
    for flags, kwargs in cmd.args:
        if kwargs.get("help") == argparse.SUPPRESS:
            continue
        parts.append(_optional(flags, kwargs) if flags[0].startswith("-") else _positional(flags[0], kwargs))
    return " ".join(parts)


def _help(text: str | None, kwargs: dict) -> str:
    text = (text or "").strip()
    if "%(" in text:
        try:
            text = text % {"default": kwargs.get("default"), "choices": kwargs.get("choices")}
        except (KeyError, ValueError, TypeError):
            pass
    return " ".join(text.split())


def commands() -> list:
    """Evisay's own commands (a test may register a throwaway one in the same process: not listed)."""
    cli._load_groups()
    return [c for _k, c in sorted(cli._REGISTRY.items()) if c.handler.__module__.startswith("evisay.cli.")]


def markdown() -> str:
    groups: dict[str, list] = {}
    for cmd in commands():
        groups.setdefault(cmd.group, []).append(cmd)
    out = [INTRO, "## Groups\n", " · ".join(f"[{g}](#{g})" for g in groups) + "\n"]
    for g, cmds in groups.items():
        out.append(f"## {g}\n")
        for cmd in cmds:
            head = f"**`{usage(cmd)}`**"
            out.append(f"{head}  \n{_help(cmd.help, {})}\n" if cmd.help else f"{head}\n")
            options = [(f, k) for f, k in cmd.args if k.get("help") and k.get("help") != argparse.SUPPRESS]
            for flags, kwargs in options:
                name = max(flags, key=len) if flags[0].startswith("-") else f"<{kwargs.get('metavar') or flags[0]}>"
                out.append(f"- `{name}`: {_help(kwargs['help'], kwargs)}")
            if options:
                out.append("")
    return "\n".join(out).rstrip() + "\n"


if __name__ == "__main__":
    print(markdown(), end="")
