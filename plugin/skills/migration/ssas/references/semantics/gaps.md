# Gaps and status

## Behaviour
Anything the converter cannot reproduce exactly becomes a gap, never a guess. Each gap names
who can close it: `rerun` (an option or input fixes it) or `human` (a reviewed decision).

## Mapping to status
| Open gaps | Status |
|---|---|
| any `rerun`, or a structural error | `blocked` |
| only `human`, or a gap marked `unresolvable` | `needs_review` |
| none | `complete` |

`validate --out <dir>` recomputes the status from `manifest.json` `gaps` and `errors`; generated families close their
own gaps when they are emitted.

## Generated objects
`manifest.json` (`gaps`, `gap_counts`, `errors`, `issue_counts`) and `conversion_report.md`.

## Code
`scripts/ssas_semantic_view_converter/compile/gaps.py`: `build_gaps`, `status`, `_close_by_converter`;
`scripts/ssas_semantic_view_converter/validate/run.py`; `scripts/ssas_semantic_view_converter/emit/artifacts.py`: `render_report`, `gap_counts`.

## Tests
`tests/ssas/test_package.py` (`test_validate_stamps_needs_review`,
`test_validate_stamps_complete_when_every_gap_is_closed`,
`test_validate_refuses_to_stamp_a_blocked_conversion`), `test_units.py` (`test_status_order`),
`test_ytd_generated_output.py`, `test_skill_contract.py`.
