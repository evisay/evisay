"""The pattern that keeps subagents from searching or copying the home folder is linear, and matches exactly the lines
the pattern it replaced matched (that one was quadratic: 69 s on 150 KB of `cp `, past the hook's time limit)."""
import random
import re
import time
from pathlib import Path

import pytest

from evisay import hooks

OLD = r"\b(grep|rg|ag|ack|find|tar|zip|rsync|cp)\b[^|;&]*(\.(?:evisay|assay)\b|(?:EVISAY|ASSAY)_HOME)"
NEW = hooks.QA_HOME_SEARCH.pattern
CORPUS = Path(__file__).parent / "fixtures" / "gh_commands.txt"

OLD_NAME = "as" + "say"  # the product's former name, built so the word itself appears only in pattern texts
OLD_UP = OLD_NAME.upper()
H = "~/" + ".evisay/projects"
A = "~/." + OLD_NAME + "/db"
WORDS = ["grep", "rg", "ag", "ack", "find", "tar", "zip", "rsync", "cp"]
LINES = (
    [f"{w} x {H}" for w in WORDS] + [f"{w} x {A}" for w in WORDS]
    + [f"{w} -r x $EVISAY_HOME" for w in WORDS[:4]] + [f"{w} x \"${OLD_UP}_HOME/y\"" for w in WORDS[4:]]
    + [
        f"ls {H}", f"cat {H}", f"echo grep; ls {H}", f"grep x | ls {H}", f"grep x & ls {H}", f"grep x && ls {H}",
        f"grep x || ls {H}", f"grep x ; ls {H}", f"grep x\nls {H}", f"ls; grep -r x {H}", f"ls | grep x {H}",
        f"ls & cp {H} /tmp", f"GREP x {H}", f"greps x {H}", f"xgrep x {H}", f"grep-x {H}", f"/usr/bin/grep x {H}",
        f"grep{H}", "grep x ~/.evisayx", "grep x ~/.evisay_old", "grep x ~/.evisay", f"grep x .{OLD_NAME}", "grep x evisay",
        "grep x EVISAY_HOM", "grep x MY_EVISAY_HOME", "grep x evisay_home", "cp;.evisay", "cp|.evisay", "cp&.evisay",
        "cp.evisay", "cp .evisay.cp", f"find / -name '*.{OLD_NAME}'", "zip z . -i '.evisay/*'", "rg -n 'x' .evisay-ci",
        "grep " * 50 + H, "grep " * 50 + "; " + H, f"(grep x {H})", f"$(grep x {H})", f"`grep x {H}`",
        f"cat <<'EOF'\ngrep {H}\nEOF", f"tar|zip|cp {H}", f"ack;ag|rg&find {H}", f"git log | grep x {H}",
        "evisay gate list", f"echo {H} | grep x", f"grep x {H} | head", "cpx .evisay", "grep x ~/.EVISAY",
    ]
)


def corpus_lines():
    for line in CORPUS.read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#"):
            yield line.split("  ==> ")[0].replace("{NL}", "\n")


def test_the_new_pattern_matches_exactly_the_lines_the_old_one_did():
    assert NEW != OLD
    lines = LINES + list(corpus_lines())
    assert len(LINES) >= 60 and len(lines) > 600
    assert [line for line in lines if bool(re.search(OLD, line)) != bool(re.search(NEW, line))] == []
    assert 30 <= sum(bool(re.search(NEW, line)) for line in LINES) <= len(LINES) - 20  # both kinds are exercised


def test_the_patterns_agree_on_random_lines():
    rnd = random.Random(11)
    tokens = ["cp", "rg", "tar", "cps", "xcp", "x", "-", ".", "/", ".evisay", "." + OLD_NAME, "evisay", "EVISAY_HOME",
              OLD_UP + "_HOME", "_HOME", "|", ";", "&", " ", " ", "\n", "\t", "'", '"', "$", "_"]
    lines = ["".join(rnd.choice(tokens) for _ in range(rnd.randint(1, 14))) for _ in range(20_000)]
    assert [line for line in lines if bool(re.search(OLD, line)) != bool(re.search(NEW, line))] == []
    assert sum(bool(re.search(NEW, line)) for line in lines) > 500


@pytest.mark.parametrize("line", ["cp " * 340_000 + "; gh issue close 6",
                                  " ".join(WORDS) * 60_000 + "; gh issue close 6"])
def test_the_pattern_is_fast_on_a_long_line(line):
    assert len(line) >= 1_000_000
    start = time.perf_counter()
    hooks.QA_HOME_SEARCH.search(line)
    assert time.perf_counter() - start < 0.5
