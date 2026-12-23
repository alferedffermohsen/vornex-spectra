#!/usr/bin/env python
"""Compatibility entry point for deployment tools that look at the repository root."""

import sys
from pathlib import Path


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent / "backend"))
    from manage import main

    main()
