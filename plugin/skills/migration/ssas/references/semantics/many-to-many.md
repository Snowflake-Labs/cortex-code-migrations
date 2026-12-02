# Many-to-many dimensions

## SSAS behaviour
A many-to-many dimension reaches the fact through an intermediate measure group. A fact row is
counted once per member it reaches, and once in a total even if it reaches several members.
SSAS only returns members present in the intermediate table.

## Snowflake mapping
Every many-to-many dimension is bridged. The bridge is a DISTINCT view on (shared key, member
key); the fact gets a generated row id when it has no key. Dimensions that share one
intermediate get one *joint* bridge, so a tuple is counted through one intermediate row only.
The shared key must be proven from relationship metadata (names alone do not prove it), and
the proof queries are emitted.

## Generated objects
- Bridge views in `deploy_all.sql`; `manifest.json` `bridges` lists the usages that are
  `ambiguous` or `unsupported` (resolved ones are not listed).
- Proof checks in `validation.sql` (dependency of member on shared key, full tuples incl. NULLs).
- `manifest.json` `bridged_dimensions` and generated instructions telling callers to filter those
  dimensions `IS NOT NULL`.

## Edge cases
- **NULL:** dependency counts use full tuples including NULLs and delimiters; duplicate pairs are
  not violations.
- **Unknown:** members absent from the bridge are not returned, matching SSAS.
- **All:** a fact reached through several members counts once in the total only when the query
  does not group by the bridged dimension.
- **YTD / prior families** keep the many-to-many dimensions and their bridges.

## Code
- `scripts/ssas_semantic_view_converter/link/bridge_paths.py`: `link_many_to_many`, `connect_many_to_many`, `shared_proved`, `build_bridge`.
- `scripts/ssas_semantic_view_converter/link/bridges.py`: `BridgeBuilder`; `link/bridge_keys.py`: the key evidence and proof SQL it mixes in.
- `scripts/ssas_semantic_view_converter/families/ytd_m2m.py`: `_m2m_bridges`, `build_m2m_families`.

## Tests
`tests/ssas/test_bridge_proof.py`, `test_m2m_joint_bridge.py`, `test_ytd_m2m.py`,
`test_prior_family_closure.py` (`test_family_keeps_many_to_many_dimensions_and_their_bridges`),
`test_package.py` (`test_many_to_many_is_always_bridged`), `test_supported_paths.py`
(`test_bridged_fact_without_a_key_gets_a_generated_row_id`).

## Parity and known deviations
Bridged slices matched on the reference cube's compared cells. Semi-additive metrics cannot be
bridged in Snowflake and use flattened views ([semi-additive.md](semi-additive.md)).
