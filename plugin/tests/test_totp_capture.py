import json
import stat

import pytest

from evisay import cli, paths, secrets

KEY = "JBSWY3DPEHPK3PXP"
OTHER = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"


@pytest.fixture
def page(tmp_path, monkeypatch):
    """A fake playwright-cli: `eval … --filename F` writes $FAKE_PAGE (a file's content) to F."""
    bindir = tmp_path / "bin"
    bindir.mkdir()
    script = bindir / "playwright-cli"
    script.write_text('#!/bin/sh\nout=""\nprev=""\nfor a in "$@"; do\n'
                      '  if [ "$prev" = "--filename" ]; then out="$a"; fi\n  prev="$a"\ndone\n'
                      '[ -n "$out" ] && cat "$FAKE_PAGE" > "$out"\nexit 0\n')
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("PATH", f"{bindir}:/usr/bin:/bin")
    content = tmp_path / "page.txt"
    monkeypatch.setenv("FAKE_PAGE", str(content))
    return content


@pytest.fixture(autouse=True)
def registered(run_cli, project, svc):
    run_cli("project", "use", "ACME")
    svc.add_credential("ACME", "editor", "login_totp")
    svc.add_credential("ACME", "plain", "login")


def _run(capsys, *argv):
    code = cli.main(list(argv))
    return code, json.loads(capsys.readouterr().out)


def _no_tmp_left():
    return not any(paths.tmp_dir().glob("*totp*")) if paths.tmp_dir().exists() else True


def test_capture_from_otpauth_link(page, capsys):
    page.write_text(f'<a href="otpauth://totp/Acme:editor?issuer=Acme&amp;secret={KEY}&amp;digits=6">QR</a>')
    code, out = _run(capsys, "secret", "capture-totp", "editor", "--session", "s1")
    assert code == 0 and out["captured"] is True and out["source"] == "otpauth"
    assert secrets.provider().get("editor.totp") == KEY
    assert KEY not in json.dumps(out) and _no_tmp_left()


def test_capture_from_key_shown_as_text(page, capsys):
    page.write_text("<p>Can't scan? Enter this key:</p><code>jbsw y3dp ehpk 3pxp</code><p>AUTHENTICATION</p>")
    code, out = _run(capsys, "secret", "capture-totp", "editor", "--session", "s1")
    assert code == 0 and out["source"] == "text"
    assert secrets.provider().get("editor.totp") == KEY


def test_capture_nothing_found(page, capsys):
    page.write_text("<p>Two-factor authentication is ENABLED for this ACCOUNT</p>")
    code, out = _run(capsys, "secret", "capture-totp", "editor", "--session", "s1")
    assert code != 0 and out["error"]["code"] == "totp_not_found"
    assert secrets.provider().get("editor.totp") is None and _no_tmp_left()


def test_capture_two_different_keys_is_ambiguous(page, capsys):
    page.write_text(f"<code>{KEY}</code><code>{OTHER}</code>")
    code, out = _run(capsys, "secret", "capture-totp", "editor", "--session", "s1")
    assert code != 0 and out["error"]["code"] == "totp_ambiguous"
    assert KEY not in json.dumps(out) and OTHER not in json.dumps(out)


def test_capture_needs_login_totp_credential(page, capsys):
    page.write_text(f"<code>{KEY}</code>")
    code, _ = _run(capsys, "secret", "capture-totp", "plain", "--session", "s1")
    assert code != 0 and secrets.provider().get("plain.totp") is None


def test_visible_capture_needs_project_opt_in(run_cli, svc, capsys):
    code, out = _run(capsys, "secret", "capture-totp", "editor", "--from-text", f"otpauth://totp/x?secret={KEY}")
    assert code != 0 and out["error"]["code"] == "visible_capture_not_allowed"
    run_cli("project", "set", "ACME", "secrets.allow_visible_totp_capture", "true",
            "--base-version", svc.get_project("ACME").settings_version)
    code, out = _run(capsys, "secret", "capture-totp", "editor", "--from-text", f"otpauth://totp/x?secret={KEY}")
    assert code == 0 and out["source"] == "otpauth"
    assert secrets.provider().get("editor.totp") == KEY
    code, out = _run(capsys, "secret", "capture-totp", "editor", "--from-text", "gezd gnbv gy3t qojq gezd gnbv gy3t qojq")
    assert code == 0 and secrets.provider().get("editor.totp") == OTHER


def test_capture_needs_session_or_text(capsys):
    code, _ = _run(capsys, "secret", "capture-totp", "editor")
    assert code != 0


def test_inline_image_data_is_not_a_key(page, capsys):
    page.write_text('<img src="data:image/png;base64,iVBORw0KGgo/ABCDEFGHJKLMNP23WXYZ+abc">'
                    "\x00EVISAY-VISIBLE-TEXT\x00Enter this key: JBSW Y3DP EHPK 3PXP")
    code, out = _run(capsys, "secret", "capture-totp", "editor", "--session", "s1")
    assert code == 0 and secrets.provider().get("editor.totp") == KEY


def test_ordinary_words_are_not_a_key(page, capsys):
    page.write_text("\x00EVISAY-VISIBLE-TEXT\x00Scan this code into your apps then type the code here")
    code, out = _run(capsys, "secret", "capture-totp", "editor", "--session", "s1")
    assert code != 0 and out["error"]["code"] == "totp_not_found"


def test_page_saved_as_json_string(page, capsys):
    raw = (f'<a href="otpauth://totp/Acme:editor?secret={KEY}">QR</a><img src="data:image/png;base64,iVBOR/ABCD'
           'EFGHJKLMNP23WXYZ+abc">\x00EVISAY-VISIBLE-TEXT\x00Scan the QR code')
    page.write_text(json.dumps(raw))
    code, out = _run(capsys, "secret", "capture-totp", "editor", "--session", "s1")
    assert code == 0 and out["source"] == "otpauth"
    assert secrets.provider().get("editor.totp") == KEY


@pytest.mark.parametrize("typed", [
    KEY, "jbsw y3dp ehpk 3pxp", "JBSWY3DPEHPK3PXP====", "JBSW-Y3DP-EHPK-3PXP", f"otpauth://totp/Acme:qa%40acme.test?secret={KEY}&issuer=Acme",
    f"  otpauth://totp/x?issuer=Acme&secret={KEY.lower()}&period=30\n"])
def test_key_from_input_reads_a_key_or_an_otpauth_link(typed):
    from evisay import totp_capture
    assert totp_capture.key_from_input(typed) == KEY


@pytest.mark.parametrize("typed", ["", "hello world", "123456", "234567", "otpauth://totp/x?issuer=Acme", "JBSWY3DP!!",
                                   "JBSWY3DPEHPK3PXPA"])  # 17 characters: not decodable base32
def test_key_from_input_refuses_what_is_not_a_key(typed):
    from evisay import totp_capture
    from evisay.errors import Invalid
    with pytest.raises(Invalid, match="authenticator key"):
        totp_capture.key_from_input(typed)


def test_secret_set_stores_a_totp_key_normalised(run_cli, monkeypatch):
    import io
    monkeypatch.setattr("sys.stdin", io.StringIO(f"otpauth://totp/x?secret={KEY}\n"))
    run_cli("secret", "set", "shop-admin.totp")
    assert secrets.provider().get("shop-admin.totp") == KEY


def test_key_from_input_keeps_short_keys_that_worked_before():
    from evisay import totp_capture
    assert totp_capture.key_from_input("jbswy3dp") == "JBSWY3DP"  # the 8-character key of many examples
