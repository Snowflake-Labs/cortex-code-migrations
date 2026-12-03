#!/usr/bin/env python3
# Copyright 2026 Snowflake Inc.
# SPDX-License-Identifier: Apache-2.0
"""Stabilize stage timing helpers for the performance-improvement-proposal.

Writes phases/<stage>/timing.json with markers_in/out, wall_ms, agent_count, sql_calls.
"""
from __future__ import annotations

import json
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator


TIMING_SCHEMA_VERSION = 1


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def timing_path(unit_dir: Path, stage: str) -> Path:
    return unit_dir / "stabilization" / "phases" / stage / "timing.json"


def write_timing(
    unit_dir: Path,
    stage: str,
    *,
    wall_ms: float,
    markers_in: int = 0,
    markers_out: int = 0,
    agent_count: int = 0,
    sql_calls: int = 0,
    extra: dict[str, Any] | None = None,
) -> Path:
    path = timing_path(unit_dir, stage)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload: dict[str, Any] = {
        "schema_version": TIMING_SCHEMA_VERSION,
        "stage": stage,
        "wall_ms": round(wall_ms, 3),
        "markers_in": markers_in,
        "markers_out": markers_out,
        "agent_count": agent_count,
        "sql_calls": sql_calls,
        "recorded_at": now_iso(),
        "proposal": "performance-improvement-proposal",
    }
    if extra:
        payload["extra"] = extra
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return path


@contextmanager
def stage_timer(unit_dir: Path, stage: str, **kwargs: Any) -> Iterator[dict[str, Any]]:
    """Context manager that records wall time for a stabilize stage."""
    state: dict[str, Any] = {
        "markers_in": kwargs.get("markers_in", 0),
        "markers_out": kwargs.get("markers_out", 0),
        "agent_count": kwargs.get("agent_count", 0),
        "sql_calls": kwargs.get("sql_calls", 0),
        "extra": kwargs.get("extra"),
    }
    t0 = time.perf_counter()
    try:
        yield state
    finally:
        wall_ms = (time.perf_counter() - t0) * 1000.0
        write_timing(
            unit_dir,
            stage,
            wall_ms=wall_ms,
            markers_in=int(state.get("markers_in", 0)),
            markers_out=int(state.get("markers_out", 0)),
            agent_count=int(state.get("agent_count", 0)),
            sql_calls=int(state.get("sql_calls", 0)),
            extra=state.get("extra"),
        )


def load_timing(unit_dir: Path, stage: str) -> dict[str, Any] | None:
    path = timing_path(unit_dir, stage)
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def collect_stage_timings(unit_dir: Path) -> list[dict[str, Any]]:
    """Load every phases/*/timing.json under the unit, ordered by recorded_at then name."""
    phases_root = unit_dir / "stabilization" / "phases"
    if not phases_root.is_dir():
        return []
    rows: list[dict[str, Any]] = []
    for child in phases_root.iterdir():
        if not child.is_dir():
            continue
        path = child / "timing.json"
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        data.setdefault("stage", child.name)
        rows.append(data)
    rows.sort(key=lambda r: (str(r.get("recorded_at") or ""), str(r.get("stage") or "")))
    return rows


def burn_down_summary(unit_dir: Path) -> dict[str, Any]:
    """Aggregate Stage-0 → residual → final marker burn-down for reports."""
    stages = collect_stage_timings(unit_dir)
    by_stage = {str(s.get("stage")): s for s in stages}
    s0 = by_stage.get("S0-prepass") or {}
    markers_in = int(s0.get("markers_in") or 0)
    markers_out = int(s0.get("markers_out") or markers_in)
    cleared = max(0, markers_in - markers_out)
    # No S0-prepass timing.json → 0%, not 100% (empty report must not claim burn-down).
    burn_pct = round(100.0 * cleared / markers_in, 1) if markers_in else 0.0
    return {
        "stages": stages,
        "markers_in": markers_in,
        "markers_out": markers_out,
        "cleared": cleared,
        "burn_down_pct": burn_pct,
        "s0_wall_ms": float(s0.get("wall_ms") or 0.0),
        "total_wall_ms": round(sum(float(s.get("wall_ms") or 0.0) for s in stages), 3),
    }
