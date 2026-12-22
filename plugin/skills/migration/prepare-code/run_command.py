#!/usr/bin/env python3
"""Run a preparation command while retaining its input, output and outcome."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import shutil
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path
from typing import Any, TextIO

# Command envelopes are owned by scai and vary by command.
Record = dict[str, Any]


def _write_json(path: Path, value: Record) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as tmp:
        json.dump(value, tmp)
        tmp.flush()
        os.fsync(tmp.fileno())
        temporary = Path(tmp.name)
    temporary.replace(path)


def _load_json(path: Path) -> Record:
    if not path.exists():
        return {}
    value = json.loads(path.read_text())
    if not isinstance(value, dict):
        raise TypeError(f"{path} must be a JSON object")
    return value


def _is_execution_waves(command: list[str]) -> bool:
    if command[1:3] != ["assessment", "waves"]:
        return False
    # Options may precede a business subcommand. Consume only execution options,
    # including their values (a literal prioritize pattern can itself be "plan").
    value_options = {"--min-size", "--max-size", "--prioritize"}
    args = iter(command[3:])
    for arg in args:
        option, separator, _ = arg.partition("=")
        if option in value_options:
            if not separator and next(args, None) is None:
                return False
        elif arg not in {"--json", "--no-category-waves"}:
            return False
    return True


def _save_latest(project: Path, record: Record) -> None:
    state = project / ".scai/prepare-code"
    if record["operation"] != "import":
        _write_json(state / f"{record['operation']}.json", record)
        command = record["command"]
        if record["operation"] == "waves" and _is_execution_waves(command):
            # Business planning does not write registry execution assignments.
            _write_json(state / "execution-waves.json", record)
        return
    path = state / "imports.json"
    saved = _load_json(path)
    entries = saved.setdefault("imports", [])
    if not isinstance(entries, list):
        raise TypeError(f"{path}: imports must be an array")
    entries[:] = [e for e in entries if e["input_path"] != record["input_path"]]
    entries.append(record)
    _write_json(path, saved)


def _snapshot_input(project: Path, attempt: Path, input_path: str) -> Path:
    source = Path(input_path)
    source = (source if source.is_absolute() else project / source).resolve(strict=True)
    # Importing a tree that contains its own journal would copy it recursively.
    if source == project or source in attempt.parents:
        raise ValueError(
            "Import a source folder, not the project or its journal's ancestor"
        )
    destination = attempt / "input"
    if source.is_dir():
        shutil.copytree(source, destination)
        return destination
    destination.mkdir()
    shutil.copy2(source, destination / source.name)
    return destination / source.name


def _run(command: list[str], project: Path, attempt: Path) -> int:
    # Streams go directly to durable files, surviving a killed parent or reset.
    with (
        (attempt / "stdout.txt").open("w") as stdout,
        (attempt / "stderr.txt").open("w") as stderr,
    ):
        process = subprocess.Popen(command, cwd=project, stdout=stdout, stderr=stderr)
        return process.wait()


def _read_envelope(output: str) -> Record:
    envelope = json.loads(output)
    if not isinstance(envelope, dict) or not isinstance(envelope.get("success"), bool):
        raise TypeError("scai returned no valid JSON result envelope")
    return envelope


def _write_output(output: bytes, stream: TextIO) -> None:
    buffer = getattr(stream, "buffer", None)
    if buffer is not None:
        stream.flush()
        buffer.write(output)
        buffer.flush()
    else:
        stream.write(output.decode("utf-8"))
        stream.flush()


def run_command(
    project: Path,
    operation: str,
    input_path: str | None,
    command: list[str],
    *,
    material_signature: str | None = None,
) -> int:
    """Persist pending state before executing and the exact result before returning."""
    project = project.resolve()
    expected = {
        "import": {("code", "add"), ("code", "extract")},
        "convert": {("code", "convert")},
        "waves": {("assessment", "waves")},
    }
    if (
        len(command) < 3
        or tuple(command[1:3]) not in expected[operation]
        or "--json" not in command
    ):
        raise ValueError("Use the matching scai command with --json")
    if operation == "import" and not input_path:
        raise ValueError(
            "Import needs --input (a source path or extraction connection name)"
        )
    if operation == "waves" and not material_signature:
        raise ValueError("Waves needs --material-signature from preparation.signature")
    attempt = project / "artifacts/prepare-code/commands" / uuid.uuid4().hex
    attempt.mkdir(parents=True)
    record: Record = {
        "operation": operation,
        "command": command.copy(),
        "result": None,
        "exit_code": None,
        "attempt_path": str(attempt.relative_to(project)),
        "started_at": dt.datetime.now(dt.UTC).isoformat(),
    }
    if input_path:
        record["input_path"] = input_path
    if operation == "waves":
        record["material_signature"] = material_signature
    _write_json(attempt / "result.json", record)
    _save_latest(project, record)
    try:
        if tuple(command[1:3]) == ("code", "add"):
            source_index = next(
                i + 1 for i, arg in enumerate(command) if arg in ("-i", "--input")
            )
            record["original_input"] = command[source_index]
            snapshot = _snapshot_input(project, attempt, command[source_index])
            command[source_index] = str(snapshot)
        record["executed_command"] = command
        _write_json(attempt / "result.json", record)
        exit_code = _run(command, project, attempt)
        record["exit_code"] = exit_code
        record["result"] = _read_envelope(
            (attempt / "stdout.txt").read_text(encoding="utf-8")
        )
    except (OSError, ValueError, TypeError, StopIteration) as error:
        # Preserve raw output; missing/malformed output is an unsuccessful attempt.
        record["capture_error"] = str(error)
        record["result"] = {"success": False, "error": {"message": str(error)}}
        if record["exit_code"] is None:
            record["exit_code"] = 1
    record["finished_at"] = dt.datetime.now(dt.UTC).isoformat()
    _write_json(attempt / "result.json", record)
    _save_latest(project, record)
    for stream in ("stdout", "stderr"):
        path = attempt / f"{stream}.txt"
        if path.exists():
            _write_output(
                path.read_bytes(),
                sys.stdout if stream == "stdout" else sys.stderr,
            )
    if record.get("capture_error") or not (attempt / "stdout.txt").exists():
        _write_output((json.dumps(record["result"]) + "\n").encode("utf-8"), sys.stdout)
    _write_output(f"Saved preparation command: {attempt}\n".encode("utf-8"), sys.stderr)
    return record["exit_code"] or (0 if record["result"]["success"] else 1)


def main() -> int:
    """Run the selected command in its project."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, default=Path.cwd())
    parser.add_argument(
        "--operation", choices=["import", "convert", "waves"], required=True
    )
    parser.add_argument("--input")
    parser.add_argument("--material-signature")
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    return run_command(
        args.project,
        args.operation,
        args.input,
        command,
        material_signature=args.material_signature,
    )


if __name__ == "__main__":
    sys.exit(main())
