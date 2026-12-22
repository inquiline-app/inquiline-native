# SPDX-License-Identifier: MIT
"""Imports the vendored Asahi installer modules (MIT, ../asahi) without modifying them."""
import os, sys
_here = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "asahi")
if _here not in sys.path:
    sys.path.insert(0, _here)
import util, diskutil   # noqa: E402
