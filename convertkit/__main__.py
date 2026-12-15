"""Module entry point enabling `python -m convertkit`."""

from __future__ import annotations

import sys

from convertkit.cli import main

if __name__ == "__main__":
    sys.exit(main())
