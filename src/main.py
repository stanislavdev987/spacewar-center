#!/usr/bin/python3
"""System launcher for Spacewar Центр."""
import sys

sys.path.insert(0, "/usr/lib/spacewar-center")
from spacewar_center.app import main  # noqa: E402

raise SystemExit(main())
