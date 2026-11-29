#!/usr/bin/env python3
"""Development entry point; installed command is seraph-memory-migrate."""
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from seraph_platform.cli import main

if __name__=='__main__':raise SystemExit(main())
