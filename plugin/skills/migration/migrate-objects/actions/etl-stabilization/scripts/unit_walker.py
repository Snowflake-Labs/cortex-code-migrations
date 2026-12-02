#!/usr/bin/env python3
# Copyright 2026 Snowflake Inc.
# SPDX-License-Identifier: Apache-2.0
"""Multi-unit claim walker for the performance-improvement-proposal.

Parallelize packages (units), never parallel writers on the same orchestration SQL.
"""
from __future__ import annotations

import argparse
import json
import os
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def claims_path(etl_root: Path) -> Path:
    return etl_root / "stabilization-claims.json"


def _lock_path(etl_root: Path) -> Path:
    return etl_root / "stabilization-claims.lock"


def load_claims(etl_root: Path) -> dict:
    path = claims_path(etl_root)
    if not path.is_file():
        return {"claims": {}, "updated_at": now_iso()}
    return json.loads(path.read_text(encoding="utf-8"))


@contextmanager
def _exclusive_lock(etl_root: Path) -> Iterator[None]:
    """Exclusive create-or-wait lock via O_EXCL (portable, no fcntl required)."""
    lock = _lock_path(etl_root)
    lock.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.time() + 30
    while True:
        try:
            fd = os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, str(os.getpid()).encode())
            os.close(fd)
            break
        except FileExistsError:
            if time.time() > deadline:
                raise TimeoutError(f"timed out waiting for {lock}")
            time.sleep(0.05)
    try:
        yield
    finally:
        try:
            lock.unlink()
        except FileNotFoundError:
            pass


def save_claims(etl_root: Path, data: dict, *, already_locked: bool = False) -> None:
    """Atomic write. When already_locked, caller holds `_exclusive_lock`."""

    def _write() -> None:
        data["updated_at"] = now_iso()
        path = claims_path(etl_root)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, path)

    if already_locked:
        _write()
        return
    with _exclusive_lock(etl_root):
        _write()


def list_units(etl_root: Path) -> list[Path]:
    units = []
    for child in sorted(etl_root.iterdir()):
        if not child.is_dir():
            continue
        if child.name in {"etl_configuration", "etl_instrumentation", "openflow", "stabilization-library"}:
            continue
        if any(child.glob("*.sql")) or any(child.rglob("dbt_project.yml")):
            units.append(child)
    return units


def _try_claim_locked(
    data: dict,
    unit: Path,
    *,
    worker: str,
    lease_s: int,
) -> bool:
    key = unit.name
    now = time.time()
    existing = data["claims"].get(key)
    if existing:
        status = existing.get("status")
        if status == "done":
            return False
        # Any unexpired claim is exclusive — including the same worker name
        # (two processes under $USER must pass distinct --worker ids).
        if existing.get("expires_at", 0) > now:
            return False
    data["claims"][key] = {
        "worker": worker,
        "unit": str(unit),
        "claimed_at": now_iso(),
        "expires_at": now + lease_s,
        "status": "claimed",
    }
    return True


def claim_unit(etl_root: Path, unit: Path, *, worker: str, lease_s: int = 3600) -> bool:
    with _exclusive_lock(etl_root):
        data = load_claims(etl_root)
        if not _try_claim_locked(data, unit, worker=worker, lease_s=lease_s):
            return False
        save_claims(etl_root, data, already_locked=True)
        return True


def release_unit(etl_root: Path, unit: Path, worker: str, status: str = "done") -> None:
    with _exclusive_lock(etl_root):
        data = load_claims(etl_root)
        key = unit.name
        c = data["claims"].get(key)
        if c and c.get("worker") == worker:
            c["status"] = status
            # Keep done claims non-claimable; only free the lease for abandoned work.
            if status == "done":
                c["expires_at"] = time.time() + 10**9
            else:
                c["expires_at"] = time.time()
            c["released_at"] = now_iso()
            save_claims(etl_root, data, already_locked=True)


def resolve_worker(worker: str | None) -> str:
    """Stable id for this claim/release pair. Never default to $USER alone —
    parallel agents under one login would collide; pass --worker per agent.
    """
    if worker:
        return worker
    return f"walker-{uuid.uuid4().hex[:8]}"


def claim_batch(etl_root: Path, *, max_units: int, worker: str | None = None) -> tuple[str, list[str]]:
    worker_id = resolve_worker(worker)
    claimed: list[str] = []
    # Hold the lock across the whole batch so two workers cannot race on the same units.
    with _exclusive_lock(etl_root):
        data = load_claims(etl_root)
        for unit in list_units(etl_root):
            if len(claimed) >= max_units:
                break
            if _try_claim_locked(data, unit, worker=worker_id, lease_s=3600):
                claimed.append(str(unit))
        if claimed:
            save_claims(etl_root, data, already_locked=True)
    return worker_id, claimed


def main() -> None:
    ap = argparse.ArgumentParser(description="ETL unit claim walker")
    ap.add_argument("etl_root", type=Path, help="snowflake/_etl directory")
    ap.add_argument("--max-units", type=int, default=4)
    ap.add_argument("--worker", default=None)
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--release", metavar="UNIT", help="Release a claimed unit (name or path)")
    ap.add_argument("--release-status", default="done")
    args = ap.parse_args()
    if args.list:
        print(json.dumps([str(u) for u in list_units(args.etl_root)], indent=2))
        return
    worker_id = resolve_worker(args.worker)
    if args.release:
        unit = Path(args.release)
        if not unit.is_absolute():
            unit = args.etl_root / unit.name
        release_unit(args.etl_root, unit, worker_id, status=args.release_status)
        print(json.dumps({"worker": worker_id, "released": str(unit), "status": args.release_status}, indent=2))
        return
    worker_id, claimed = claim_batch(args.etl_root, max_units=args.max_units, worker=worker_id)
    print(json.dumps({"worker": worker_id, "claimed": claimed}, indent=2))


if __name__ == "__main__":
    main()
