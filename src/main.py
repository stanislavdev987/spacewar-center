#!/usr/bin/python3
"""System launcher for Spacewar Центр."""
import sys

sys.path.insert(0, "/usr/lib/spacewar-center")
if sys.argv[1:] == ["--report"]:
    # Text only, without GTK: works over SSH when the desktop does not start.
    from spacewar_center.report import main  # noqa: E402
else:
    from spacewar_center.app import main  # noqa: E402

raise SystemExit(main())
