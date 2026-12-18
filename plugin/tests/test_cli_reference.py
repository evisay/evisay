"""docs/cli.md lists every command and is regenerated with them."""
from pathlib import Path

from evisay import cli, cli_reference

DOC = Path(__file__).resolve().parents[2] / "docs" / "cli.md"


def test_the_command_reference_is_up_to_date():
    assert DOC.read_text(encoding="utf-8") == cli_reference.markdown(), (
        "docs/cli.md is out of date: run `python -m evisay.cli_reference > ../docs/cli.md` from plugin/")


def test_every_command_is_in_the_reference():
    text = cli_reference.markdown()
    cmds = cli_reference.commands()
    assert len(cmds) > 200
    for cmd in cmds:
        assert f"**`{cli_reference.usage(cmd)}" in text, (cmd.group, cmd.name)


def test_a_command_a_test_registers_is_not_listed():
    @cli.command("dummyref", "x", help="throwaway")
    def _x(args):
        return {}

    try:
        assert "dummyref" not in cli_reference.markdown()
    finally:
        cli._REGISTRY.pop(("dummyref", "x"))


def test_usage_reads_like_a_command_line():
    cmd = cli._REGISTRY[("project", "delete")]
    assert cli_reference.usage(cmd).startswith("evisay project delete <key> --confirm <confirm>")
