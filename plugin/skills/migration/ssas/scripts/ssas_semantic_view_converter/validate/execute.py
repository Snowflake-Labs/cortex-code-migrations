"""Run the generated validation.sql in parallel Snowflake sessions and classify every result.

Each statement is one read-only check. A value is a failure when its column is in
``MUST_BE_ZERO_CHECKS`` and not 0 (NULL included: a parity side that returned nothing is not
proof), information otherwise; a statement Snowflake rejects is an
error that is recorded without stopping the run.

Scheduling: heaviest first, so the slowest checks do not start last and stretch the wall time.
A statement's weight is how many statements of the script read the same ``FROM``/``JOIN`` objects
(a view many checks read is usually a wide, expensive one), then its length.
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
import time
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from pathlib import Path

import sqlparse

from ..emit.artifacts import VALIDATION_SQL
from ..model.vocabulary import MUST_BE_ZERO_CHECKS

RESULTS_JSON = "validation_results.json"
QUERY_TAG = "ssas_validation"
INSTALL_HINT = (
    "snowflake-connector-python is not installed; install the converter's `execution` extra: "
    "`uv sync --extra execution`, or run with `uv run --extra execution ...`"
)

_READ_ONLY = ("SELECT", "WITH")
_SOURCES = re.compile(r"\b(?:FROM|JOIN)\s+([A-Za-z_][\w$]*(?:\.[A-Za-z_][\w$]*)*)", re.IGNORECASE)


@dataclass
class Check:
    index: int
    sql: str
    description: str

    @property
    def sql_hash(self) -> str:
        return hashlib.sha256(self.sql.encode("utf-8")).hexdigest()[:16]


@dataclass
class CheckResult:
    index: int
    sql_hash: str
    description: str
    status: str = "pass"
    columns: list[str] = field(default_factory=list)
    rows: list[list] = field(default_factory=list)
    elapsed_ms: int = 0
    error: str | None = None


def split_checks(script: str) -> list[Check]:
    """One check per non-empty statement; the comment lines before it become its description."""
    checks: list[Check] = []
    for statement in sqlparse.parse(script):
        code = sqlparse.format(str(statement), strip_comments=True).strip().rstrip(";").strip()
        if not code:
            continue
        checks.append(Check(len(checks), code, _description(str(statement))))
    return checks


def _description(statement: str) -> str:
    """The comment block right above the statement; a blank line ends a block, so file headers drop out."""
    comments: list[str] = []
    for line in (line.strip() for line in statement.strip().splitlines()):
        if not line:
            comments = []
        elif line.startswith("--"):
            comments.append(line[2:].strip())
        else:
            break
    return " ".join(comments)


def reject_writes(checks: list[Check]) -> None:
    """Validation must be read-only: refuse the script before any session opens."""
    bad = [c.index for c in checks if not c.sql.lstrip("( \n").upper().startswith(_READ_ONLY)]
    if bad:
        raise ValueError(f"{VALIDATION_SQL} statements {bad} are not SELECT/WITH; refusing to run it")


def schedule(checks: list[Check]) -> list[Check]:
    """Heaviest first: statements whose sources the most checks share, then the longest."""
    sources = {c.index: set(m.upper() for m in _SOURCES.findall(c.sql)) for c in checks}
    readers = Counter(name for names in sources.values() for name in names)

    def weight(check: Check) -> tuple[int, int]:
        return max((readers[name] for name in sources[check.index]), default=0), len(check.sql)

    return sorted(checks, key=weight, reverse=True)


def classify(columns: list[str], rows: list[list]) -> str:
    for row in rows:
        for column, value in zip(columns, row):
            if column.lower() in MUST_BE_ZERO_CHECKS and value != 0:
                return "fail"
    if any(column.lower() in MUST_BE_ZERO_CHECKS for column in columns):
        return "pass"
    return "info"


def snowflake_connect(connection: str, warehouse: str | None = None) -> Callable[[], object]:
    """A connect function for a ``connections.toml`` name; fails here, before any worker, without the connector."""
    try:
        import snowflake.connector
    except ImportError as exc:
        raise RuntimeError(INSTALL_HINT) from exc
    params: dict = {"connection_name": connection, "session_parameters": {"QUERY_TAG": QUERY_TAG}}
    if warehouse:
        params["warehouse"] = warehouse
    return lambda: snowflake.connector.connect(**params)


class _Sessions:
    """One connection per worker thread, opened on its first check and reused for the rest."""

    def __init__(self, connect: Callable[[], object]):
        self._connect = connect
        self._local = threading.local()
        self._lock = threading.Lock()
        self.opened: list = []

    def get(self):
        if not hasattr(self._local, "conn"):
            self._local.conn = self._connect()
            with self._lock:
                self.opened.append(self._local.conn)
        return self._local.conn

    def close(self) -> None:
        for conn in self.opened:
            conn.close()


def _run_one(sessions: _Sessions, check: Check) -> CheckResult:
    result = CheckResult(check.index, check.sql_hash, check.description)
    started = time.monotonic()
    try:
        cursor = sessions.get().cursor()
        try:
            cursor.execute(check.sql)
            result.rows = [list(row) for row in cursor.fetchall()]
            result.columns = [d[0] for d in cursor.description or []]
        finally:
            cursor.close()
        result.status = classify(result.columns, result.rows)
    except Exception as exc:  # noqa: BLE001 - one rejected check must not stop the others
        result.status, result.error = "error", f"{type(exc).__name__}: {exc}"
    result.elapsed_ms = int((time.monotonic() - started) * 1000)
    return result


def execute(checks: list[Check], connect: Callable[[], object], parallel: int) -> list[CheckResult]:
    sessions = _Sessions(connect)
    try:
        with ThreadPoolExecutor(max_workers=parallel) as pool:
            results = list(pool.map(lambda check: _run_one(sessions, check), schedule(checks)))
    finally:
        sessions.close()
    return sorted(results, key=lambda r: r.index)


def summary(results: list[CheckResult], wall_seconds: float, parallel: int) -> dict:
    counts = Counter(r.status for r in results)
    return {
        "total": len(results),
        "passed": counts["pass"],
        "failed": counts["fail"],
        "info": counts["info"],
        "errors": counts["error"],
        "wall_seconds": round(wall_seconds, 1),
        "parallel": parallel,
    }


def exit_code(report: dict) -> int:
    return 0 if not report["failed"] and not report["errors"] else 1


def run_validation(
    out_dir: str,
    connect: Callable[[], object],
    parallel: int = 8,
    results_path: str | None = None,
) -> dict:
    """Run ``<out>/validation.sql``, write the per-check results and return the summary."""
    if parallel < 1:
        raise ValueError("--parallel must be at least 1")
    script = Path(out_dir) / VALIDATION_SQL
    if not script.is_file():
        raise FileNotFoundError(f"{script} does not exist; run convert --out {out_dir} first")
    checks = split_checks(script.read_text(encoding="utf-8"))
    reject_writes(checks)
    started = time.monotonic()
    results = execute(checks, connect, parallel)
    report = summary(results, time.monotonic() - started, parallel)
    target = Path(results_path) if results_path else Path(out_dir) / RESULTS_JSON
    target.write_text(
        json.dumps({"summary": report, "checks": [asdict(r) for r in results]}, indent=2, default=str),
        encoding="utf-8",
    )
    return report
