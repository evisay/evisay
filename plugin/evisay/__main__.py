import sys

from evisay import compat

compat.adopt_old_environment()  # ASSAY_* (formerly Assay) still work: before the hooks and the CLI read anything

if sys.argv[1:2] == ["hook"]:
    # Hooks must work on a bare python3 (3.9, no venv): avoid importing the CLI and its dependencies.
    from evisay.hooks import main as hook_main

    sys.exit(hook_main(sys.argv[2:]))

from evisay.launcher import follow  # noqa: E402

code = follow(sys.argv[1:])  # typed in a terminal after a plugin update: run the newly installed version
if code is not None:
    sys.exit(code)

from evisay.cli import main  # noqa: E402

sys.exit(main())
