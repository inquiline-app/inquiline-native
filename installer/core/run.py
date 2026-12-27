# SPDX-License-Identifier: MIT
"""Starts the engine from its own folder only, whatever the environment says (python3 -I run.py ...)."""
import os, runpy, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
runpy.run_module("inqnative", run_name="__main__", alter_sys=True)
