# Copyright 2026 Snowflake Inc.
# SPDX-License-Identifier: Apache-2.0
"""Make `helpers` and the skill scripts importable from any pytest working directory."""
from __future__ import annotations

import sys
from pathlib import Path

_TESTS_DIR = Path(__file__).resolve().parent
for _path in (_TESTS_DIR, _TESTS_DIR.parent):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))
