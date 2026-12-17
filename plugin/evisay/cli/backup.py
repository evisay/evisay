from pathlib import Path

from evisay.cli import arg, command
from evisay.cli._common import backend


@command("backup", "",
         help="Export whole projects (--project KEY, repeatable, or --all) into a .evisay bundle: their rows, the "
              "users they reference (name and email only), and their evidence bytes. Refs and rows that point "
              "outside the chosen projects are left out and counted. Refused when a stored secret value (not a login name) "
              "appears in any row, unless --redact-secrets replaces each one in the bundle. Main session only.",
         args=[arg("--project", action="append", default=None, help="project key; repeat for several"),
               arg("--all", action="store_true", help="every project in the database"),
               arg("--out", required=True, help="the bundle file to write, e.g. acme.evisay"),
               arg("--allow-missing-evidence", action="store_true",
                   help="back up even though some evidence rows have no bytes anywhere"),
               arg("--force", action="store_true", help="overwrite --out if it already exists"),
               arg("--redact-secrets", action="store_true",
                   help="write each stored secret value found in a row as [redacted secret] instead of refusing; "
                        "the database is not changed, and the manifest counts what was redacted per column")])
def run(args):
    from evisay.bundle.backup import backup
    out = Path(args.out).expanduser()
    manifest = backup(backend(), out, args.project, args.all, args.allow_missing_evidence,
                      args.force, args.redact_secrets)
    return {"out": str(out), **manifest}
