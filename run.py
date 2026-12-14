#!/usr/bin/env python3
"""Launch Altruist Bot."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from altruist_bot.app import main  # noqa: E402

if __name__ == "__main__":
    main()
