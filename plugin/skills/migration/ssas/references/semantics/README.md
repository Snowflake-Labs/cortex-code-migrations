# SSAS semantics in Snowflake

How each SSAS Multidimensional behaviour the converter supports is reproduced with
Snowflake views and semantic views, and where it is not. Read [`../converter.md`](../converter.md)
first for commands and output files; to add a behaviour, see [`../extending.md`](../extending.md).

Every page has the same sections:

| Section | Answers |
|---|---|
| SSAS behaviour | What the cube returns, including at All, Unknown and empty cells. |
| Snowflake mapping | Which views and metrics reproduce it. |
| Generated objects | The files and objects the converter writes for it. |
| Edge cases | NULL vs 0, Unknown member, AutoExists, All. |
| Code | Entry points under `scripts/ssas_semantic_view_converter/`. |
| Tests | Tests under `ai/tests/ssas/` that pin the behaviour. |
| Parity | What live comparison against a source cube showed, and the known deviations. |

| Page | Behaviour |
|---|---|
| [ytd.md](ytd.md) | `YTD` / `PeriodsToDate` calculated members. |
| [parallel-period.md](parallel-period.md) | `ParallelPeriod` prior period and growth. |
| [semi-additive.md](semi-additive.md) | LastNonEmpty, LastChild, FirstNonEmpty, FirstChild. |
| [many-to-many.md](many-to-many.md) | Many-to-many dimensions and bridges. |
| [parent-child.md](parent-child.md) | Parent-child attributes. |
| [calculated-members.md](calculated-members.md) | Aliases, arithmetic, safe divide and the shape classifier. |
| [empty-cells.md](empty-cells.md) | Empty cells, NullProcessing, NULL vs 0. |
| [member-captions.md](member-captions.md) | Member caption types, `<NAME>_KEY` native keys, non-string formatting. |
| [unknown-autoexists.md](unknown-autoexists.md) | Unknown member, AutoExists, the All level. |
| [gaps.md](gaps.md) | Gaps, who closes them, and the status they produce. |

Parity numbers come from comparing a deployed conversion of a production-scale cube against
the live cube it was converted from (about 47,700 typed cells across base, YTD, prior, growth
and Power BI extractions). They are evidence for the shapes that cube uses, not a guarantee for
every cube: the converter never attests parity itself (`production_ready` needs separate evidence).
