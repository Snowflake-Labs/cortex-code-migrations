# Escalate, terminate, and report

## Escalate

Park first. Do not AskUserQuestion. The Escalations tab (and the inline Main
card) is the interrupt. An escalated object does not occupy a slot; keep
dispatching up to `N` live children while the user reads.

A child returning `stuck` is one source; the authoritative one is the queue, read
on every board read and not only when a child returns:

```
migration_status(mode="escalations")
```

It is project-wide, so it also surfaces escalations raised by another person's
agents and answers recorded in an earlier session — including one this session was
killed in the middle of. Do not open `notes` or `overrideAcceptedCases`. If the
object is not already parked, park it before reporting. A walker that returns
`stuck` may already have escalated (one stuck on a human question does; one
stuck on repeated status-source errors or an unknown ID does not), so check there for
an open row on that object before you escalate:

```
transition_status(status="escalate", task="<the task it keeps returning on>",
                  asks=["<choice>", "<choice>"],
                  cause="<sql|infra|data, from the agent's failed.error — omit it otherwise>",
                  reason="<what stopped you>", where="id = '<id>'")
```

`asks` is required. When the object and task already have an open row, the
call reuses it, rewrites it with this call's reason and asks, and lists it
under `alreadyEscalated`: the user still sees one question, with the latest
diagnosis. Report one concise line — for example
`dbo.AuditTrail: parked on migrateData — CLR is not enabled on the source` — and
return to the board and pool. Do not number the choices, call AskUserQuestion, or
wait for a chat answer. A parent that asks in chat instead of parking leaves
Escalations at 0/0 and the object Open.

If the user replies in this same parent Cortex conversation, re-read
`migration_status(mode="escalations")`, match the explicit reply to its open
row, and relay the user's words verbatim:

```
transition_status(status="answer", task="<parked task>",
                  resolution="<guidance|decompose|skip|skip_data|needs_repair|unvalidated>",
                  reason="<the user's words>", where="id = '<id>'")
```

When the user says to leave an object parked (stop, leave it, they will fix it
themselves), relay it as `resolution="needs_repair"`, never `guidance`: guidance
un-parks the object and the board hands it to a walker that only parks it again.
For several objects parked at the same task, answer them in one call per task with
`where="id IN ('<id1>', '<id2>')"`. `needs_repair` leaves nothing to send.

Only the autonomous parent may make this call in `subagent_mode`; Cortex stamps
the current parent identity, so do not pass `agent_id`. Never call
`status="answer"` without an explicit user reply. Never infer a decision from
child output or your own diagnosis. Never use an answer to bypass a precondition.
Walkers cannot answer. "Accept as is" (`mark_done`) is the user's alone, on the
escalation card, and only a `validateData`, `validateView` or `runTests` escalation
offers it: when they say it in chat, point them at the card instead of relaying it.

An isolation opt-in row (`task=runTests`, reason starting "Isolation opt-in for this project:") is one question for the whole project. When the user answers any of them, map the answered text exactly:
- `Yes, test on the live target` → `configure(isolation_strategy="auto")`;
- `No, keep clone` → `configure(isolation_strategy="clone")`;
- any other text (a Clarify reply) → apply nothing: relay it as `guidance` and re-ask with the same two asks.

After applying a value, read `configure`'s reply, then answer every open isolation opt-in row with the user's exact words in one call, `transition_status(status="answer", task="runTests", resolution="guidance", reason="<their words>", where="id IN ('<a>', '<b>', …)")`:
- `Set isolation_strategy: …` → later-send those objects.
- `… can't be edited in place …` → nothing was set. Park each of those objects again with one rewrite question, `transition_status(status="escalate", task="runTests", cause="infra", asks=[{"value": "rewrite", "label": "Yes, rewrite it"}, {"value": "keep", "label": "No, leave it"}], reason="Isolation rewrite for this project: May I rewrite test_config.yaml in the standard layout to set isolation_strategy to '<value>'? Any comments in it would be lost.", where="id = '<id>'")`. Do not later-send them.
- any other `Warning: …` → nothing was set. Park each of those objects again with the same two opt-in asks and `reason="Isolation opt-in for this project: <the reply verbatim>"`. Do not later-send them.

An isolation rewrite row (reason starting "Isolation rewrite for this project:") is also one question for the whole project:
- `Yes, rewrite it` → the same `configure(isolation_strategy="<value>")` with `isolation_strategy_rewrite=true`, then answer and route on its reply as above (its "can't be rewritten" reply is any other `Warning: …`);
- `No, leave it` → apply nothing; answer every open rewrite row with their words, then later-send those objects;
- any other text → apply nothing: relay it as `guidance` and re-ask with the same two asks.

Never apply a value the user didn't choose, and never set `isolation_strategy_rewrite` without that yes.

A needs-cloning row (`task=runTests`, reason starting "Not run: needs cloning") is that procedure only. A recovery row (reason starting "Recovery required:") is that object only. Map the answered text exactly:
- `Switch this project to clone (needs CREATE DATABASE)` → `configure(isolation_strategy="clone")`; then answer every open isolation row (opt-in, needs-cloning and recovery) with the user's exact words in one call, `transition_status(status="answer", task="runTests", resolution="guidance", reason="<their words>", where="id IN ('<a>', '<b>', …)")`, and later-send those objects;
- `Run the tests again` → answer that row the same way (`resolution="guidance"`) and later-send the object;
- `Leave this procedure not run` → answer that row the same way and do not later-send it: the procedure stays not run. Do not use `skip`, which takes the whole object out of scope.

Never pass `scope="project"`: it is refused from you, so no agent widens an answer.
When the user says an answer applies to every object, do not relay it: leave the row
open and ask them to answer it on its escalation card with "Apply this answer to
every object in this project" ticked. Relaying it first closes the card and its box.
Then later-send from `answered` as for any answer. An answer they applied that way reaches every walker you start
afterwards as `standingGuidance:` in its `walker_prompt`; do not paste it into
other objects' prompts yourself.

When `answered` shows a new human row, later-send with
`guidance: <their words>` for `guidance` or `decompose`, except a `Leave this procedure not run` answer.
`needs_repair` stays parked. `skip` removes the object from the migration: it
leaves scope and its dependents stay blocked. `skip_data` answers only a
`migrateData` park: the table stays in the migration with its structure
deployed, but no rows are copied. It is un-parked, its `migrateData` and
`validateData` read excluded, and its dependents continue: procedure deploys and
sandboxed procedure tests proceed, while view validation and tests that would
read the empty table are skipped. Re-read the board and send it like any ready
object. Use `skip_data` only when the user's reply says to keep the table but
not its data. `mark_done` reads the task as accepted: later-send the object, and
its walk moves past that task. Never re-run or fix the accepted task.
`unvalidated` un-parks: later-send so the walker finishes the rest of its walk.
When the user says an object cannot be validated (record it as NOT VALIDATED, never passed),
relay it as `resolution="unvalidated"` at its verification task, never `guidance`: guidance
lets the walker close the task, which then counts as validated.
A table whose `validateData` compared schema and counts only (`error: uncompared`:
no key, LOB columns only, or a column scope) takes the same answer at `validateData`.
One answer's `where` may cover a whole wave of such tables, e.g. every parked
`validateData` with `uncompared` the user accepted in one reply.

Do not send an escalated object without an answer already on the row.
`error="human"` has no failure transition, so it remains parked until its stamp
is cleared.

A transient failure whose condition demonstrably cleared is not a decision.
Use a remediated reset to unpark it without recording a human choice.

A missing dependency (`reason: "missing"`) needs the register, stub, or
out-of-scope menu from [the interactive flow](../../SKILL.md). Register and stub
are dispatchable work. Keep scope and unmet-requirement choices parked.

Not every escalation is a failure. Missing source definitions, no Snowflake
equivalent, or two valid interpretations can arrive without `causeClass`.

If the user says to stop, let in-flight children land and then report.

## Termination

The loop ends only when all four conditions hold:

- `walkerRunning` is zero, no row is still unsettled at `flight=idle`, and no
  object is waiting on a relay job — that job is still the wave, even though it
  does not occupy a slot;
- the board has no ready objects;
- `next_objects` is empty;
- every remaining object is escalated, blocked, done, errored, or out of scope.

Escalated and blocked objects do not prevent termination; waiting forever for
them would hang on unanswered questions.

A leftover whose child is gone and whose object is not done is not terminal.
First-send a new child. Do not treat an empty `next_objects.objects` as an empty
wave while `leftover_claims` or `resume_waiters` is non-empty or a retained
conversation is still waiting. Credential or OAuth expiry is not a human product decision; the run
cannot continue until the owner refreshes authentication.

A ready object with nothing in flight must be dispatched or parked. If an
object returns ready again with no completed tasks and no concrete remediation
or clearing evidence, park it:

```
transition_status(status="escalate", task="<the task it keeps returning on>",
                  asks=["<the choice you cannot make for the user>"],
                  cause="<sql|infra|data, from the agent's failed.error — omit otherwise>",
                  reason="<what the two dispatches tried>", where="id = '<id>'")
```

Then report. If escalated rows or an open escalation count remain, say that the
run finished but the wave did not.

## Where state lives

Keep no private ledger. Re-read authoritative state:

| Question | Source |
|---|---|
| Claimed ready work | `my_objects_board` with `bucket=ready` |
| Unclaimed work for a free slot | `next_objects` |
| Live versus yielded children | Board `flight`; `walkerRunning` is the slot count |
| Did a walker yield? | Its stop already settled it. `flight=none` with an `agentId` is a harvested waiter; without a walker the child is gone. Do not call `agent_output`. |
| Human queue and recorded answers | `escalations` |
| Claim holder | Board `agentId` — the live session while `flight` is `running` or `idle`, and a harvested waiter when `flight=none` still carries one |
| Relay recipient | UUID in the wake line; a wake naming the parent session means read the board and pool |
| Finished object | Board `bucket=done`, closed by the machine's verified terminal |
| Unreviewed judgments | `escalations.unreviewedCount` during the loop |

Do not call `next_task`, `my_objects_summary`, `my_objects_details`, or
`task_views` from the parent. Do not maintain a private live-child set: counting a
yielded child as live from memory parks the wave on sleeps while Monitor's wake is
already consumed. A leftover uses a first send when `leftover_claims` lists it; a
wake resumes the board `agentId` it names.

Escalations survive the session; read them instead of remembering them.

## Report

Call `migration_status()` and report as [the parent skill](../../SKILL.md) does,
plus autonomous outcomes: objects finished without intervention and unreviewed
notes as object plus task only. Do not pass
`details=true` or quote SQL and choice text. Leave the notes for a person to
review — never call `transition_status(status="review")`.

Also report children dispatched, remediated tasks reset, and outcomes stamped by
an agent because the machine could not observe them.

A stage count is not a done count. Use `objects_done` from `migration_status()`
for the active wave, and when the status payload carries a `wave`, name it along
with `in_scope_all_waves` (the all-waves scope denominator) to report wave progress
rather than presenting that wave's total as the migration's. Use board `doneCount`
for claimed objects only; do not sum `stage_totals`, because an object appears once
per cleared stage.

End with a **Left** section: every object of the wave not done (`escalated`, parked,
`blocked`, `errored`), one line each with why — its open ask, the object it waits on,
the failed task. Never call the wave or the migration done while Left has a line.

Build every confirmable line from the board. A child's `result` is a claim, not
a finding. Attribute anything the board cannot confirm to the child. Do not
turn a child's `completed` response into a completion report by itself.

Finally call `speculative_sandbox(mode="sweep")`, check its preview (pairs still
without speculative.sql stay up), and call it again with its `confirm`; then `data_infrastructure(mode="down")`, or use
[the teardown skill](../../../data-infrastructure/teardown/SKILL.md) when the
project configured a `compute_pool` and data work ran.

## Resume after interruption

A killed session loses dispatch bookkeeping, not durable work. Claims,
registry stamps, git merges, escalations, and answers survive. Laptop-kill, MCP
death, and flock drop are not child death: Cortex children outlive the
session. Re-enter the autonomous skill at preflight, then read the board and
escalation queue. A row whose `flight` is `running` or
`idle` has a live child: leave it. A harvested waiter (`flight` `none` with a
full conversation UUID as `agentId`) is resumed with `task(resume=<that UUID>)`
on a wake or a 2c continue, never first-sent. An 8-character `agentId` is a
claim prefix, not a resume id. Only `leftover_claims`, open claims with no
walker, take a new first send.

Read `migration_status(mode="escalations")` before dispatch. Questions remain
open and earlier answers still need to be delivered.
