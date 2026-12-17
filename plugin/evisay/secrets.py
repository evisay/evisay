"""Secrets providers and scrubbing. Secret values are never printed, logged or put in errors."""
from __future__ import annotations

import base64
import html
import json
import os

from evisay import compat
import urllib.parse
from typing import Protocol

from evisay import config
from evisay.errors import Invalid

REDACTED = "[redacted secret]"
MIN_SCRUB_LENGTH = 4


class SecretsProvider(Protocol):
    def get(self, alias: str) -> str | None: ...

    def set(self, alias: str, value: str) -> None: ...

    def delete(self, alias: str) -> None: ...

    def aliases(self) -> list[str]: ...


class FileProvider:
    """secrets.yml (mode 0600) plus EVISAY_SECRET_* environment overrides, as config has always done."""

    def get(self, alias: str) -> str | None:
        return config.secret(alias)

    def set(self, alias: str, value: str) -> None:
        config.set_secret(alias, value)

    def delete(self, alias: str) -> None:
        config.delete_secret(alias)

    def aliases(self) -> list[str]:
        return config.secret_aliases()

    def stored_values(self, skip=lambda alias: False) -> list[str]:
        """Values kept in the file, even where an environment override hides them from get()."""
        return [v for v in (config.stored_secret(a) for a in config.secret_aliases() if not skip(a)) if v]


_PROVIDERS = {"file": FileProvider}


def provider() -> SecretsProvider:
    name = config.load()["secrets"]["provider"]
    if name not in _PROVIDERS:
        raise Invalid(f"unknown secrets provider '{name}'; use one of {sorted(_PROVIDERS)} "
                      "(evisay config set secrets.provider file)")
    return _PROVIDERS[name]()


def _b64(text: str) -> str:
    return base64.b64encode(text.encode("utf-8")).decode("ascii")


LOGIN_NAME_FIELDS = ("user", "username", "email", "login")


def is_login_name(alias: str) -> bool:
    """A login name (an alias's last field is user, username, email or login): who signs in, not a secret. Its
    value may rightly appear in data (a user's email, a page showing who is signed in), so it is never scrubbed
    and never blocks a backup; the password beside it still is a secret."""
    return "." in alias and alias.rsplit(".", 1)[1] in LOGIN_NAME_FIELDS


def _is_login_name_variable(name: str) -> bool:
    return name.rsplit("_", 1)[-1].lower() in LOGIN_NAME_FIELDS


def known_values() -> list[str]:
    """Every stored secret value and EVISAY_SECRET_* env value of 4+ characters, except login names, plus the
    base64 form of each value and of `username:password` for every credential that has both fields (the Basic
    auth header form), longest first, distinct."""
    prov = provider()
    values: set[str] = set()
    aliases = prov.aliases()
    for alias in aliases:
        value = None if is_login_name(alias) else prov.get(alias)
        if value:
            values.add(value)
    stored = getattr(prov, "stored_values", None)
    if stored:
        values.update(stored(skip=is_login_name))
    for name, value in os.environ.items():
        if compat.is_secret_variable(name) and value and not _is_login_name_variable(name):
            values.add(value)
    raw = {v for v in values if len(v) >= MIN_SCRUB_LENGTH}
    out = set(raw)
    out.update(_b64(v) for v in raw)
    for alias in aliases:
        if alias.endswith(".password"):
            user, password = prov.get(alias[:-len("password")] + "username"), prov.get(alias)
            if user and password:
                out.add(_b64(f"{user}:{password}"))
    return sorted(out, key=lambda v: (-len(v), v))


def scrub(text: str | None, values: list[str] | None = None) -> str | None:
    """Replace every known secret value, and its HTML-escaped and URL-encoded forms, in text. Pass `values`
    (from known_values()) to scrub several fields without re-reading the secret stores each time."""
    if not text:
        return text
    forms: set[str] = set()
    for value in (known_values() if values is None else values):
        forms.update((value, html.escape(value), html.escape(value, quote=False),
                      urllib.parse.quote(value, safe=""), urllib.parse.quote_plus(value),
                      json.dumps(value)[1:-1], json.dumps(value, ensure_ascii=False)[1:-1]))
    for form in sorted(forms, key=lambda f: (-len(f), f)):
        if form:
            text = text.replace(form, REDACTED)
    return text
