"""Command line: convert a cube, then stamp the manifest once the semantic views are verified in Snowflake."""

from __future__ import annotations

import argparse
import json
import sys

from .compile.compiler import compile_cube
from .emit.artifacts import write_output
from .model.contracts import Options, load_mapping
from .model.vocabulary import Status
from .read.xmla import load
from .validate.execute import exit_code, run_validation, snowflake_connect
from .validate.run import validate

EXIT_NOT_COMPLETE = 2

_EPILOG = """exit codes:
  0  done
  1  error, or validate found the output blocked
  2  convert only: --fail-unless-complete was given and the status is not complete

convert writes conversion_report.md, manifest.json, deploy_all.sql, validation.sql and semantic_views/*.yaml
to --out. Read conversion_report.md first, run deploy_all.sql then validation.sql in Snowflake, then run
validate --out <dir> --snowflake-verified.

run-validation --out <dir> --connection <name> runs validation.sql in parallel sessions (needs the
`execution` extra), writes validation_results.json and exits 1 on any failed or errored check. The
sequential `snow sql -f validation.sql` still works but takes far longer on a large cube. --parallel is
bounded by the warehouse size and its multi-cluster settings; beyond that, queries only queue."""


def parse_period_key_steps(values: list[str]) -> dict[str, int]:
    """Parse reviewed ``DIMENSION/LEVEL=STEP`` prior-year key decisions."""
    steps: dict[str, int] = {}
    for value in values:
        key, separator, raw_step = value.rpartition("=")
        if not separator or not key or not raw_step.isdigit() or int(raw_step) <= 0:
            raise ValueError("--period-key-step must be DIMENSION/LEVEL=POSITIVE_INTEGER")
        steps[key] = int(raw_step)
    return steps


def parse_calculated_hierarchies(values: list[str]) -> dict[str, dict[str, str]]:
    """Parse exact, reviewed calculated-member hierarchy decisions."""
    bindings: dict[str, dict[str, str]] = {}
    for value in values:
        member, separator, target = value.partition("=")
        parts = target.split("/")
        if not separator or "=" in target or len(parts) != 2 or not member.strip() or not all(p.strip() for p in parts):
            raise ValueError("--calculated-hierarchy must be CALCULATED_MEMBER=DIMENSION/HIERARCHY")
        member = member.strip()
        binding = {"cubeDimension": parts[0].strip(), "hierarchy": parts[1].strip()}
        if member in bindings:
            kind = "duplicate" if bindings[member] == binding else "conflicting"
            raise ValueError(f"--calculated-hierarchy has {kind} bindings for {member!r}")
        bindings[member] = binding
    return bindings


def _convert(args: argparse.Namespace) -> int:
    options = Options(
        source_database=args.source_database,
        source_schema=args.source_schema,
        target_database=args.target_database,
        target_schema=args.target_schema,
        semantic_view_name=args.name,
        view_prefix=args.view_prefix,
        cube=args.cube,
        flatten_attributes=args.flatten_attribute or None,
        period_key_steps=parse_period_key_steps(args.period_key_step),
        calculated_hierarchies=parse_calculated_hierarchies(args.calculated_hierarchy),
        hierarchy_levels=args.hierarchy_levels,
        target_mapping=load_mapping(args.mapping),
    )
    compilation = compile_cube(load(args.input), options)
    manifest = write_output(compilation, args.out, stub_tables=args.stub_tables)
    print(
        json.dumps(
            {
                "status": manifest["status"],
                "semantic_views": [v["name"] for v in manifest["semantic_views"]],
                "gap_counts": manifest["gap_counts"],
                "issue_counts": manifest["issue_counts"],
                "out": args.out,
            },
            indent=2,
        )
    )
    return EXIT_NOT_COMPLETE if args.fail_unless_complete and manifest["status"] != Status.COMPLETE else 0


def _validate(args: argparse.Namespace) -> int:
    result = validate(args.out, snowflake_verified=args.snowflake_verified)
    print(
        json.dumps(
            {
                "ok": result.ok,
                "status": result.manifest["status"],
                "production_ready": result.manifest["production_ready"],
                "problems": result.problems,
            },
            indent=2,
        )
    )
    return 0 if result.ok else 1


def _run_validation(args: argparse.Namespace) -> int:
    try:
        connect = snowflake_connect(args.connection, args.warehouse)
    except RuntimeError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    report = run_validation(args.out, connect, parallel=args.parallel, results_path=args.results)
    print(json.dumps(report, indent=2))
    return exit_code(report)


def _convert_parser(sub: argparse._SubParsersAction) -> None:
    convert = sub.add_parser("convert", help="convert an SSAS Multidimensional project")
    convert.add_argument("input", help=".dwproj, project directory, .xmla or .asdatabase")
    convert.add_argument("--out", required=True)
    convert.add_argument(
        "--source-database",
        help="database holding the migrated source tables; default is the mapping's target_database",
    )
    convert.add_argument("--source-schema", help="schema of the migrated tables; default is the DSV schema")
    convert.add_argument("--target-database", required=True, help="database for the views and semantic views")
    convert.add_argument("--target-schema", required=True)
    convert.add_argument("--mapping", help="JSON mapping of DSV tables to migrated tables, with the target inventory")
    convert.add_argument("--view-prefix", default="V_")
    convert.add_argument("--name", help="semantic view base name; default SV_<cube>")
    convert.add_argument("--cube", help="cube name when the project has several")
    _convert_options(convert)
    convert.set_defaults(run=_convert)


def _convert_options(convert: argparse.ArgumentParser) -> None:
    convert.add_argument(
        "--flatten-attribute",
        action="append",
        default=[],
        metavar="DIMENSION.ATTRIBUTE",
        help="bridged attribute that gets a flattened view for semi-additive metrics (repeatable); "
        "default: every visible attribute of each bridged dimension",
    )
    convert.add_argument(
        "--period-key-step",
        action="append",
        default=[],
        metavar="DIMENSION/LEVEL=STEP",
        help="reviewed distance of one year in a stored period key; emits a proof query (repeatable)",
    )
    convert.add_argument(
        "--calculated-hierarchy",
        action="append",
        default=[],
        metavar="CALCULATED_MEMBER=DIMENSION/HIERARCHY",
        help="exact reviewed hierarchy binding for a hierarchyless YTD member (repeatable)",
    )
    convert.add_argument(
        "--hierarchy-levels", type=int, default=8, help="level columns exposed for a flattened parent-child hierarchy"
    )
    convert.add_argument("--stub-tables", action="store_true", help="also write 00_stub_tables.sql for test schemas")
    convert.add_argument("--fail-unless-complete", action="store_true", help="exit 2 unless the status is complete")


def _check_parser(sub: argparse._SubParsersAction) -> None:
    check = sub.add_parser("validate", help="recompute the status from manifest.json and stamp it")
    check.add_argument("--out", required=True)
    check.add_argument(
        "--snowflake-verified",
        action="store_true",
        help="deploy_all.sql created every semantic view and each was queried",
    )
    check.set_defaults(run=_validate)


def _run_validation_parser(sub: argparse._SubParsersAction) -> None:
    run = sub.add_parser("run-validation", help="run validation.sql in parallel Snowflake sessions")
    run.add_argument("--out", required=True, help="convert output directory holding validation.sql")
    run.add_argument("--connection", required=True, help="connection name in connections.toml")
    run.add_argument("--parallel", type=int, default=8, help="concurrent sessions (default 8)")
    run.add_argument("--warehouse", help="warehouse override for every session")
    run.add_argument("--results", help="results JSON path; default <out>/validation_results.json")
    run.set_defaults(run=_run_validation)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ssas_semantic_view_converter",
        description=__doc__,
        epilog=_EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--debug", action="store_true", help="re-raise errors with the full traceback")
    sub = parser.add_subparsers(dest="command", required=True)
    _convert_parser(sub)
    _check_parser(sub)
    _run_validation_parser(sub)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        return args.run(args)
    except (ValueError, FileNotFoundError) as exc:
        if args.debug:
            raise
        print(f"error: {exc}", file=sys.stderr)
        return 1
