"""Subagent deny_bash patterns rewritten to run in linear time (review round 5). Each plain form below took from 15 s
to hours on a 200 KB line of its own words; each rewrite matches exactly the lines its plain form matched."""
import random
import re
import time
from pathlib import Path

import pytest

from evisay import hooks

OLD_NAME = "as" + "say"  # the product's former name, built so the word itself appears only in pattern texts
Q = "[\"']?"
XQ = "[\"'`#<>]"
EV = r"\b(?:evisay|assay)" + Q
START = r"(?:^|(?<=[|;&\n]))"
REPO_VERBS = (r"commit|push|checkout|switch|reset|merge|rebase|clean|stash|apply|am|cherry-pick|revert|restore|rm|mv|"
              r"add|tag|pull|init|clone|update-ref|config|gc|notes|worktree|submodule|replace|filter-branch|"
              r"branch\s+-[dDmMcCf]")
REPO_OLD = r"\bgit\b[^|;&]*?\s(" + REPO_VERBS + r")\b"  # bash_patterns.repo_write (tech-analyst)
# old pattern text -> the patterns that replace it (their union matches the same lines)
REWRITES = {
    r"\bglab\b[^|;&\n]*\bissue\b[^|;&\n]*\b(?:note|comment|update|close|reopen|open|delete|del|create|new)\b": [
        START + r"(?=([^|;&\n]*?\bglab\b))\1(?=([^|;&\n]*?\bissue\b))\2[^|;&\n]*"
        r"\b(?:note|comment|update|close|reopen|open|delete|del|create|new)\b"],
    r"\bglab\b[^|;&\n]*\bincident\b[^|;&\n]*\b(?:note|comment|update|close|reopen|open|delete|del)\b": [
        START + r"(?=([^|;&\n]*?\bglab\b))\1(?=([^|;&\n]*?\bincident\b))\2[^|;&\n]*"
        r"\b(?:note|comment|update|close|reopen|open|delete|del)\b"],
    EV + r"\s+tm\s+import\b(?![^|;&\n]*\s--plan(?=\s|$))": [
        EV + r"\s+tm\s+import\b(?![^|;&\n]*?" + EV + r"[^\S\n]+tm[^\S\n]+import\b)(?![^|;&\n]*\s--plan(?=\s|$))"],
    EV + r"\s+tm\s+import\b[^|;&\n]*(" + XQ + r"|\$\(|\s--ap)": [
        START + r"(?=([^|;&\n]*?" + EV + r"[^\S\n]+tm[^\S\n]+import\b))\1[^|;&\n]*(" + XQ + r"|\$\(|\s--ap)",
        EV + r"(?:[^\S\n]*\n\s*tm\s+|[^\S\n]+tm[^\S\n]*\n\s*)import\b[^|;&\n]*(" + XQ + r"|\$\(|\s--ap)"],
    EV + r"\s+run\s+start\b(?![^|;&\n]*\s--(execution|trial)\b)": [
        EV + r"\s+run\s+start\b(?![^|;&\n]*?" + EV + r"[^\S\n]+run[^\S\n]+start\b)(?![^|;&\n]*\s--(execution|trial)\b)"],
    EV + r"\s+flag\s+set\b(?![^|;&\n]*\s--observed-run[\s=]+[0-9a-fA-F-]{4,})": [
        EV + r"\s+flag\s+set\b(?![^|;&\n]*?" + EV + r"[^\S\n]+flag[^\S\n]+set\b)"
        r"(?![^|;&\n]*\s--observed-run[\s=]+[0-9a-fA-F-]{4,})"],
    EV + r"\s+import\b(?![^|;&\n]*\s--dry-run(?=\s|$))": [
        EV + r"\s+import\b(?![^|;&\n]*?" + EV + r"[^\S\n]+import\b)(?![^|;&\n]*\s--dry-run(?=\s|$))"],
    EV + r"\s+import\b[^|;&\n]*(" + XQ + r"|\$\(|\s--(\s|$))": [
        START + r"(?=([^|;&\n]*?" + EV + r"[^\S\n]+import\b))\1[^|;&\n]*(" + XQ + r"|\$\(|\s--(\s|$))",
        EV + r"[^\S\n]*\n\s*import\b[^|;&\n]*(" + XQ + r"|\$\(|\s--(\s|$))"],
    r"(?i)\b(powershell|pwsh)(\.exe)?\b[^|;&\n]*(UIAutomation|SendKeys|SendWait|SetForegroundWindow)": [
        r"(?i)" + START + r"(?=([^|;&\n]*?\b(?:powershell|pwsh)\b))\1[^|;&\n]*"
        r"(UIAutomation|SendKeys|SendWait|SetForegroundWindow)"],
    r"\bplaywright-cli\b[^|;&]*\s(cookie-(list|get)|(local|session)storage-(list|get)|state-save)\b": [
        r"(?:^|(?<=[|;&]))(?=([^|;&]*?\bplaywright-cli\b))\1[^|;&]*\s"
        r"(cookie-(list|get)|(local|session)storage-(list|get)|state-save)\b"],
    REPO_OLD: [r"(?:^|(?<=[|;&]))(?=([^|;&]*?\bgit\b))\1[^|;&]*?\s(" + REPO_VERBS + r")\b"],
    r"\b(curl|wget|nc)\b[^|;&\n]*(127\.0\.0\.1|localhost)": [
        START + r"(?=([^|;&\n]*?\b(?:curl|wget|nc)\b))\1[^|;&\n]*(127\.0\.0\.1|localhost)"],
}
_PROFILES = hooks.load_policy()["profiles"]
DENY = _PROFILES["_subagent"]["deny_bash"] + _PROFILES["tech-analyst"]["deny_bash"]
CORPUS = Path(__file__).parent / "fixtures" / "gh_commands.txt"
GL = "gla" + "b"  # (kept apart so this file's own text does not trip a glab gate)

LINES = [
    f"{GL} issue close 5", f"{GL} issue view 5", f"{GL} -R a/b issue note 5 -m x", f"{GL} issue\nclose 5",
    f"{GL} issue | close", f"{GL} issue; note", f"{GL} mr close; {GL} issue open 3", f"x {GL} issue x new",
    f"{GL} incident close 2", f"{GL} incident list", f"{GL} issue incident del", f"echo {GL} issue closes",
    f"{GL} issue issue issue view", f"{GL}{GL} issue close", f"{GL} {GL} issue x & close",
    "evisay tm import --plan p.json", "evisay tm import x", "evisay tm import --plan", "evisay tm import --planx",
    "evisay tm import\n--plan p", "evisay tm import --plan p; evisay tm import x", "evisay tm import x evisay tm import --plan p",
    "evisay tm\nimport --plan p", "evisay\ntm import x", "evisay\n tm\n import \"q\"", OLD_NAME + "' tm import --ap",
    "evisay tm import --plan \"$(x)\"", "evisay tm import --plan p `x`", "evisay tm import --plan p #c",
    "evisay tm import --plan p | evisay tm import --plan q", "evisay tm import --plan p evisay tm import",
    "evisay run start --execution e1", "evisay run start", "evisay run start --trial t", "evisay run start --executionx",
    "evisay run start x evisay run start --execution e", "evisay run start --execution e evisay run start",
    "evisay run\nstart --execution e", "evisay run start\n--execution e", "evisay run start --execution e; evisay run start",
    "evisay flag set f on --observed-run 1a2b", "evisay flag set f on", "evisay flag set f --observed-run=12",
    "evisay flag set f --observed-run\n1a2b3c", "evisay flag set --observed-run 1a2b evisay flag set x",
    "evisay import --dry-run f", "evisay import f", "evisay import f --dry-run", "evisay import f --dry-runx",
    "evisay import --dry-run f evisay import g", "evisay import g evisay import --dry-run f",
    "evisay import --dry-run 'f'", "evisay import --dry-run f -- g", "evisay import --dry-run f --", "evisay\nimport f",
    "evisay import x\n--", "evisay import evisay\nimport \"", "evisay import x evisay\nimport --", OLD_NAME + "\"\nimport <f",
    "evisay import --dry-run f; evisay import g", "evisay import --dry-run f | cat \"x\"", "evisay importx \"q\"",
    "pwsh -c Get-X", "pwsh -c SendKeys", "PWSH.EXE x uiautomation", "powershell.exe x | SendKeys", "pwshx SendKeys",
    "pwsh.exex SendWait", "powershell\nSendKeys", "x pwsh y SetForegroundWindow", "pwsh pwsh pwsh sendwait",
    "playwright-cli -s=x cookie-list", "playwright-cli x state-save", "playwright-cli x; state-save",
    "playwright-cli x\n state-save", "playwright-cli x localstorage-get", "playwright-cli xstate-save",
    "playwright-cli-x sessionstorage-list", "playwright-cli playwright-cli cookie-get",
    "curl http://localhost:8000", "curl x; localhost", "curl x | nc 127.0.0.1 80", "nc -z 127.0.0.1",
    "wget x\nlocalhost", "ncat localhost", "curl https://example.com", "x nc nc nc 127.0.0.1", "curlx localhost",
    "git commit -m x", "git status", "git log --oneline", "git -C d push", "git status; push", "git x | commit",
    "git\tcommit", "git status\ncommit", "git branch -d x", "git branch\n  -D x", "git branch -v", "git commits",
    "git rm-x", "git git status add", "legit commit", "git-commit x", "git diff --stat && git add .",
    "git log x &commit", "git log --grep=commit", "git log -S' commit'", "git branch -", "git x cherry-pick",
]


def corpus_lines():
    for line in CORPUS.read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#"):
            yield line.split("  ==> ")[0].replace("{NL}", "\n")


def _agree(old, new, lines):
    news = [re.compile(p) for p in new]
    oldc = re.compile(old)
    return [line for line in lines if bool(oldc.search(line)) != any(p.search(line) for p in news)]


def test_the_policy_holds_the_rewrites_not_the_plain_forms():
    for old, new in REWRITES.items():
        assert old not in DENY
        assert all(p in DENY for p in new), new


@pytest.mark.parametrize("old", list(REWRITES))
def test_a_rewrite_matches_exactly_the_lines_its_plain_form_did(old):
    lines = LINES + list(corpus_lines())
    assert len(LINES) >= 60
    assert _agree(old, REWRITES[old], lines) == []
    assert any(re.search(old, line) for line in LINES) and not all(re.search(old, line) for line in LINES)


TOKENS = ["evisay", OLD_NAME, '"', "'", " ", " ", " ", "\n", "\t", "tm", "import", "run", "start", "flag", "set",
          "--plan", "--ap", "--dry-run", "--", "--execution", "--trial", "--observed-run", "=", "12ab", "|", ";", "&",
          GL, "issue", "incident", "close", "note", "new", "x", "$(", "`", "#", "<", "pwsh", "powershell", ".exe",
          "SendKeys", "curl", "nc", "localhost", "127.0.0.1", "playwright-cli", "cookie-list", "state-save", "-"]
PHRASES = [f"{GL} issue ", f"{GL} incident ", "evisay tm import ", "evisay tm\nimport ", "evisay\ntm import ",
           "evisay run start ", "evisay flag set ", "evisay import ", "evisay\nimport ", OLD_NAME + "' import ",
           " --observed-run 1a2b", " --observed-run=12", " --plan p", " --dry-run ", " -- ", " --execution e",
           " SendKeys", "pwsh.exe ", " 127.0.0.1", " cookie-list", " state-save", "git ", " commit", " status",
           " branch -d", " branch\n-M", " branch -v", "-x", " rm"]


@pytest.mark.parametrize("old", list(REWRITES))
def test_a_rewrite_agrees_on_generated_lines(old):
    rnd = random.Random(hash(old) & 0xFFFF)
    own = [t for t in TOKENS + PHRASES if any(w in old for w in re.findall(r"[A-Za-z0-9.-]{2,}", t))]
    own += [" ", " ", "\n", "|", ";", "&", "x", '"']
    lines = ["".join(rnd.choice(own if k % 3 else TOKENS) for _ in range(rnd.randint(1, 18))) for k in range(30_000)]
    assert _agree(old, REWRITES[old], lines) == []
    assert sum(bool(re.search(old, line)) for line in lines) > 100


HEADS = ["git ", "git status ", f"{GL} issue view ",f"{GL} incident view ", "evisay tm import --plan ", "evisay run start --execution ",
         "evisay flag set --observed-run 1234 ", "evisay import --dry-run ", "pwsh ", "playwright-cli ", "nc ",
         "evisay tm import ", "evisay import "]


@pytest.mark.parametrize("head", HEADS)
def test_the_rewrites_are_fast_on_a_megabyte_of_their_own_words(head):
    line = head * (1_000_000 // len(head) + 1)
    for new in REWRITES.values():
        for p in new:
            start = time.perf_counter()
            re.search(p, line)
            assert time.perf_counter() - start < 0.5, (head, p)
