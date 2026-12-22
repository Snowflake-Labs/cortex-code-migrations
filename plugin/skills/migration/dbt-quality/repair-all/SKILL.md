---
name: dbt-quality-repair-all
parent_skill: dbt-quality
description: "Fixes every dbt-quality finding: shipped repairs first, then dbt worker subagents routed by effort, re-auditing until done. Use for: fix all findings, repair everything, fix all dbt-quality findings with subagents."
---

# Fix every finding

## Repair all findings

The shipped repairs run first; dbt worker subagents fix the rest by effort. Each worker edit shows a
review card, so the user approves every edit.

## Question gates

These gates also apply to plan-only requests. `command -v dbt` and `dbt --version` are read-only checks:
run them when needed, without asking. Before `dbt deps`, which writes packages into the project, use
`ask_user_question` and wait for approval.
Always ask about the data dictionary with a separate `ask_user_question` and
wait for the answer before planning, not as a question appended to the finished plan.
Preview approval and static-audit approval do not approve `dbt deps` or answer the dictionary question.

## Workflow

1. **Prepare dbt.** Check for dbt with `command -v dbt` and `dbt --version`; these need no approval.
   Ask with `ask_user_question` as its own question (not folded into a later approval) before
   running `dbt deps`. If dbt is missing, show the install
   choices in [repair/SKILL.md](../repair/SKILL.md), and if the user does not install it, tell
   workers `checks.dbt: not_run`. `dbt deps` makes worker checks succeed. Workers run `dbt compile`
   with a warehouse connection, `dbt parse` without.
2. **Audit.** Read level 0: `rules`, `effort` per rule, and `repairable`.
3. **Repairs first.** List the repairs, then dry-run `safe` and each review repair with matches
   (`apply: false`) and show each summary and diff before any plan, through the reviewed flow in
   [repair/SKILL.md](../repair/SKILL.md). Listing is not a preview. Audit again; the `delta` shows
   what remains.
   A repair only previewed, not applied, fixes nothing: plan its findings as still open and route
   them to workers like any other finding.
4. **Ask for a data dictionary** (a file path, or a Snowflake table or view) and any context about
   the data, as its own `ask_user_question`, and wait for the answer before planning.
5. **Plan the waves.** Route each finding by its rule's `effort` alone (the `rules` map; ignore a
   finding-level `effort` that disagrees), then group by file within a tier. A file
   with findings in several tiers gets one worker per tier, in successive waves; never raise a
   finding to a costlier tier because it shares a file:

   | `effort` | Tier | `model` | Fallback |
   | --- | --- | --- | --- |
   | `low` | low | `auto-efficient` | `auto` |
   | `medium` | medium | `auto` | none |
   | `high` | high | `auto-intelligent` | `auto` |
   | `unknown` | medium | `auto` | none |

   Every worker is the `dbt_quality_engineer` agent. The orchestrator passes `model` on every Task
   call and tells the worker its tier. If a model is unavailable, retry once with `auto` and tell
   the user once per session. A model the user names wins.
   **⚠️ STOP:** show the plan: each worker with its tier, `model`, files and finding IDs (the IDs from level 1, not rule codes), and the
   exact number of edit cards it will raise (one per file a worker edits; a number, not a range).
   State the total as the sum of the table's per-worker counts.
   Get approval.
6. **Dispatch.** Launch a swarm of agents: one worker per file group, at most 4 at a time, never one
   file in two workers. Give every worker its files and finding IDs, the warehouse connection (or
   none), the step 4 answers, and its name for `--target-path target/<worker>` and
   `--log-path target/<worker>/logs`; its dbt commands also pass `--no-send-anonymous-usage-stats`,
   or they ask. Before the first wave, read the level 2 JSON of every finding
   in the plan, every tier and every wave (one ID per call, see
   [findings levels](../references/findings-levels.md)), and pass each worker its records: after
   any edit the file fingerprint changes, so a lookup after wave 1 fails. With each record, give the
   exact command that fetches it again, `scai dbt-quality findings <finding_id> --json` with the ID
   filled in. Each finding's `rule.remediation` is its worker's plan: the worker makes
   no plan of its own, asks no approval before editing (each edit's review card is the approval),
   and needs no skill lookup. Do not re-audit between waves. Workers follow the rules in the
   `dbt_quality_engineer` agent.
7. **Check.** Read each worker's JSON block. A `fail` in `checks` goes back to the same worker once,
   then one tier up (rerun with the next tier's model); one already at `high` is reported to the
   user in the step 9 report. Answer `questions` with the user.
8. **Re-audit** and repeat from step 3 while workers can still fix findings.
9. **Report.** **⚠️ STOP:** run `dbt build` or `dbt test` only after approval.

Done means: a fresh audit, every remaining finding explained or waived with approval, and the
project's dbt checks run or reported as not run.

## Stopping Points

- ✋ Steps 1 and 3: dbt commands and each repair diff
- ✋ Step 5: wave plan and edit-card count
- ✋ Step 9: before `dbt build` / `dbt test`

## Output

The `delta`, the findings left with reasons, and each worker's `descriptions` counts (dictionary,
copied, best guess).
