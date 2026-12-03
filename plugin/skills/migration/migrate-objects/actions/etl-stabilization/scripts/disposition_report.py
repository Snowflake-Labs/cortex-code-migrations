#!/usr/bin/env python3
# Copyright 2026 Snowflake Inc.
# SPDX-License-Identifier: Apache-2.0
"""Aggregate Stage-0 prepass receipts into a residual disposition report.

    python3 disposition_report.py <ETL_ROOT> [--out DIR]

Finds every ``stabilization/planning/prepass_receipt.json`` under ETL_ROOT and
writes ``disposition_report.json`` and ``disposition_by_code.csv``. Receipts
written before classes were recorded carry no class or hash; the class is recomputed from the
codes and the hashes are left out of the duplicate counts.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from dispositions import UNKNOWN, classify_code, entry_class


def find_receipts(root: Path) -> list[Path]:
    found = []
    for dirpath, dirnames, filenames in os.walk(root):
        # Never descend into the Stage-0 snapshot.
        if Path(dirpath).name == "stabilization" and "original" in dirnames:
            dirnames.remove("original")
        if "prepass_receipt.json" in filenames and Path(dirpath).name == "planning":
            found.append(Path(dirpath) / "prepass_receipt.json")
    return sorted(found)


def build_report(root: Path) -> dict:
    by_code: dict[str, dict] = defaultdict(lambda: {"markers": 0, "units": set()})
    by_class: Counter[str] = Counter()
    block_units: dict[str, set[str]] = defaultdict(set)
    shape_units: dict[str, set[str]] = defaultdict(set)
    shape_counts: Counter[str] = Counter()
    units = 0
    early_exit = 0
    markers_total = 0
    dbt_with_residual = 0

    for path in find_receipts(root):
        try:
            receipt = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        unit = str(path.parent.parent.parent)
        units += 1
        early_exit += bool(receipt.get("early_exit"))
        dbt_with_residual += len(receipt.get("dbt_residual") or {})
        for e in receipt.get("residual") or []:
            cls = entry_class(e)
            markers_total += 1
            by_class[cls] += 1
            for code in e.get("codes") or []:
                slot = by_code[code]
                slot["markers"] += 1
                slot["units"].add(unit)
            if e.get("block_hash"):
                block_units[e["block_hash"]].add(unit)
            if e.get("shape_hash"):
                shape_units[e["shape_hash"]].add(unit)
                shape_counts[e["shape_hash"]] += 1

    codes = [
        {"code": code, "class": classify_code(code), "markers": v["markers"], "units": len(v["units"])}
        for code, v in sorted(by_code.items(), key=lambda kv: -kv[1]["markers"])
    ]
    unknown = by_class.get(UNKNOWN, 0)
    return {
        "root": str(root),
        "units": units,
        "early_exit_units": early_exit,
        "residual_markers": markers_total,
        "by_class": dict(by_class),
        "unknown_share": round(unknown / markers_total, 4) if markers_total else 0.0,
        "by_code": codes,
        "distinct_exact_blocks": len(block_units),
        "distinct_shapes": len(shape_units),
        "shapes_in_multiple_units": sum(1 for u in shape_units.values() if len(u) > 1),
        "markers_in_repeated_shapes": sum(n for sh, n in shape_counts.items() if n > 1),
        "dbt_projects_with_residual": dbt_with_residual,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description="Stage-0 residual disposition report")
    ap.add_argument("etl_root", type=Path)
    ap.add_argument("--out", type=Path, default=None, help="Output directory (default: ETL_ROOT)")
    args = ap.parse_args()
    if not args.etl_root.is_dir():
        print(f"Error: not a directory: {args.etl_root}", file=sys.stderr)
        sys.exit(1)
    report = build_report(args.etl_root)
    out = args.out or args.etl_root
    out.mkdir(parents=True, exist_ok=True)
    (out / "disposition_report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    with (out / "disposition_by_code.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["code", "class", "markers", "units"])
        w.writeheader()
        w.writerows(report["by_code"])
    print(json.dumps({k: report[k] for k in ("units", "residual_markers", "by_class", "unknown_share")}, indent=2))


if __name__ == "__main__":
    main()
