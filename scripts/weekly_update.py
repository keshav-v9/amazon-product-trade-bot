#!/usr/bin/env python
"""Weekly update entry point (wraps `rt weekly`). Exits non-zero on failure."""

import sys

from reviewtone.cli import app

if __name__ == "__main__":
    sys.argv = [sys.argv[0], "weekly", *sys.argv[1:]]
    app()
