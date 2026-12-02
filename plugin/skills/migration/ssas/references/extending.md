# Extending the converter

Add a behaviour in small, testable steps. Output is compared byte-for-byte with goldens, so a new
behaviour must not change output for cubes that do not use it. Every path below is under
`scripts/ssas_semantic_view_converter/`.

## Where code goes

Packages are layered (see [converter.md](converter.md)): `model` < `tsql` < `read` < `link` < `families` <
`compile` < `emit` < `validate`. A package imports only from the ones before it, and
`ai/tests/ssas/test_layers.py` fails on a violation. Put new code in the lowest layer that can hold it.

## The path of one new behaviour

1. **Read it.** Add the metadata to `read/` and the model in `model/`. A new calculated-member shape is
   one function appended to `RULES` in `read/mdx_kinds.py` that sets `member.kind`.
2. **Compile it.** Register a handler for the new kind in `CALCULATED_FAMILIES` in
   `compile/measures_aggregate.py`, or add a builder under `compile/`. A generated view family is a
   module under `families/` with a `build` entry point, called from `compile/compiler.py` and written by
   `emit/artifacts.py`.
3. **Fail closed.** Anything not proven from metadata becomes a gap, never a guess (below).
4. **Emit proofs.** Add the checks that make the assumption verifiable to `validation.sql`.
5. **Test it.** Add a focused test under `ai/tests/ssas/`, built from a small XMLA or the fixtures in
   `ai/tests/ssas/fixtures/`. `test_golden_output.py` must stay green without updating goldens.
6. **Document it.** Add a page under [semantics/](semantics/README.md) with the same sections as the others.

## Recipes

| To support | Edit | Files |
|---|---|---|
| A T-SQL function that maps to one Snowflake call | one entry in `RENAMED_FUNCTIONS` (`tsql/calls.py`) | 1 |
| A T-SQL function with the same name in Snowflake | one entry in `SAME_NAME_FUNCS` (`tsql/tokens.py`) | 1 |
| A T-SQL function that needs the parser or its argument count | a function and an entry in `SPECIAL_FUNCTIONS` (`tsql/calls.py`) | 1 |
| A missing argument count check | an entry in `_MIN_ARGS` or `_MIN_DATE_ARGS` (`tsql/calls.py`) | 1 |
| A simple aggregate (`Sum`, `Min`, `Max` style) | an entry in `SIMPLE_AGG` and `_NAME_ON_COLLISION` (`compile/measures_aggregate.py`) | 1 |
| A semi-additive aggregate | an entry in `SEMI_ADDITIVE` (`compile/measures_aggregate.py`) | 1 |
| A calculated-member shape | a rule in `RULES` (`read/mdx_kinds.py`) and a handler in `CALCULATED_FAMILIES` | 2 |
| A catalog feature to report only (KPI, action) | an entry in `_FEATURE_ISSUES` (`compile/compiler.py`) | 1 |
| A generated view family | a `families/` module, then `compile/compiler.py` and `emit/artifacts.py` | 3 |

Each recipe also adds one test and, when it changes behaviour, a page under `semantics/`.

## Recording a gap

When a case is not supported, say so in the output instead of converting it wrongly:

```python
state.not_converted(
    GapKind.UNCONVERTED_MEASURE,          # model/vocabulary.py
    "Sales Count",                        # the object the person will look for
    "Aggregate function AverageOfChildren is not converted",
    "AverageOfChildren",                  # the evidence copied into the gap
)
```

`not_converted` writes an error issue and a gap with an owner (`rerun` or `human`). Use `state.issue`
with `warning` or `info` for something that converted but needs a look. A gap closed by a person is
described in [semantics/gaps.md](semantics/gaps.md). Never infer an order from a name.

## Checking a change

```bash
uv run --project "<SSAS_SKILL_DIR>" pytest ai/tests/ssas
uv run --project "<SSAS_SKILL_DIR>" ruff check scripts && uv run --project "<SSAS_SKILL_DIR>" mypy
```

Run the suite once with `SSAS_LOCAL_CUBE` set to a real project when you have one; the extra checks
that need it skip otherwise (see the docstring of `ai/tests/ssas/test_golden_output.py`).
