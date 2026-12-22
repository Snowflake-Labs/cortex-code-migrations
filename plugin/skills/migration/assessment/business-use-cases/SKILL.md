---
name: business-use-cases
description: Finds the business use cases in a converted workload the way a migration engineer would, from the Code Unit Registry (CUR) through `scai assessment use-cases` and `scai assessment api`. Use during an assessment, or when someone asks which use cases a workload holds, to find one around a report, a process, a table or a description they give, or to explain a use case it found ("tell me more about the business use case X", what it still needs, what an object in it does).
parent_skill: assessment
license: Proprietary. See License-Skills for complete terms
---

# Business Use Cases

Customers hand over code and rarely know what is in it: which use cases it holds, which systems it
touches, what is missing. This skill finds out. It scans what the project holds, reads the CUR, lists the
potential use cases, reviews the best of them like a migration engineer, and presents five of them as ideas to
start from, with the rest of the list and everything the CUR got wrong. The user can then ask for more or
for one around something they name.

## What a use case is

**A use case is a set of related objects, interconnected, that does one job**: it feeds a report, builds a
mart, produces an export, runs a batch update. The objects are tables, views, files, procedures, macros,
scripts, ETL workflows and mappings, BI reports. The edges between them are what make them one use case.

Every term below is used in exactly this sense.

| Term | Meaning |
|---|---|
| **Process** | Code that runs: a procedure, macro, script (BTEQ, shell), ETL workflow or mapping, package. It reads, writes, calls. A process is never the end of a use case, however little it feeds |
| **Data object** | A table, view or file, present or missing |
| **Ending** | A data object that nothing reads and nothing calls, that something feeds. The result lands there. One use case usually has several, which share most of what is behind them |
| **Candidate** | A lead: a potential use case discovery found, a group of endings, a report, or a batch update. It has no name. You may adopt it, reshape it with a definition of your own (see Method, step 4), or pass it by |
| **Hub** | A unit that feeds many endings (a control table, a calendar, a shared lookup, or a job that writes dozens of tables). Grouping sets it aside so one shared unit does not merge unrelated endings. It is still required, and listed. The cutoff is a default lens, not a verdict: a hub can be the use case itself (a driver package), so read `hubs` in `candidates.json` and define the use case yourself when it is |
| **Missing** | The project references it but does not hold it. A missing input (source data from outside) is fine: the user must add or mock it. A missing object the project's own code should have produced is a hole, and the candidate is not deliverable until it is found |
| **Ambiguous reference** | A missing object whose name a present object might match. In ETL the database and schema live in the platform's connection configuration, not in the package, so the code cannot resolve them. See `references/method.md` |
| **Flat file** | A file an ETL job reads or writes (an SSIS Flat File source or destination, an Informatica flat-file definition). Not a CUR object, so never a member. The user has to define how Snowflake handles it. You give the context |

A pile of tables and the views over them that no code loads and no report reads is **data to migrate, not a
use case**. Say so; do not name it as an outcome.

**What kind of use case it is depends on the project.** A report that reads a mart is a business use case. A
job that masks, purges or rolls a load is a batch job. A load with its marts, an export, a feed are others.
A project with SQL and no BI has jobs and marts, not reports. Name each for what it does, not for a kind the
project does not have.

**A good candidate is deliverable.** A user must be able to take all of its objects, migrate them to
Snowflake and run the job there. Judge that from the picture the CUR gives you, within the scope the user
handed over (`workload`: SQL, ETL, BI, whatever it holds). `references/method.md` has the test. A candidate
that is not deliverable is not named.

## Who does what

Discovery counts and groups. You judge. This split is the design:

| Discovery (`scai assessment use-cases`) | You |
|---|---|
| Reads the whole CUR once, from the registry | Read what discovery cannot: names, source, comments, ETL elements |
| Finds endings, groups them by shared upstream, finds reports and batch updates: leads, not a menu | Decide whether a candidate is a real use case, or a staging copy, scratch, a test, or define a better one yourself: where it starts and where it stops |
| Computes the members, stages and gaps of whatever you define (`build`), the same way every time | Never list members: you give seeds and boundaries, `scai` computes what is inside |
| Counts, lists schemas, tokens, ETL facts, flags | Name it, say what it does in plain words, how sure you are, what is missing |
| Never names or judges | Resolve or ask about ambiguous references, explain CUR problems to the user |

Three files, three owners. `candidates.json` is discovery's, overwritten each run; never edit it.
`review.json` is yours; discovery never touches it. `built.json` is what `scai assessment use-cases build`
computes from the definitions in your review; never edit it. None of them changes the registry. You never
write back to the CUR.

All files live in `<project_dir>/artifacts/assessment/use-cases/`.

## Hard rules

1. **Never invent a unit id.** Copy every id from `candidates.json` or an API result, in a review and in a
   definition. `check` and `build` reject ids they do not know. **Never list the members of a use case you
   define**: give its seeds and where it stops, and let `build` compute the rest.
2. **Never name by guessing.** A name needs evidence you read: a source file, a header comment, an ETL
   mapping, the objects it writes. If you cannot state what a candidate does, say "not stated" and list it.
3. **Never decide by a list of names.** A schema called `STG` or a table called `TMP_X` is a reason to look,
   not a verdict. Reject a candidate only with a reason the source or the graph shows.
4. **Resolve an ambiguous reference only with evidence**, and write the evidence. Without it, mark `askUser`.
5. **Never edit the registry or `candidates.json`.**
6. Run every command from `project_dir`. Read `ok` before using any API result.
7. Write for a reader who does not know the code. No hash ids, no `g-...`, no tool names in a narrative.
8. **Never copy a command, password, connection string or host name** from a context file into any output.
9. In assessment mode you are a non-interactive sub-agent: do not ask questions. Mark what you could not
   settle `askUser` or `openQuestions` and return JSON only.
10. **Never ask for a wave size, a prioritization pattern or an ordering.** The use cases are not ranked.
11. **In the run, name at most five use cases.** They are ideas to start from, not the whole inventory. Every
    other candidate you read that could be one stays `listed`, and the user can ask to explore more. **Count only
    the use cases you name:** stop as soon as you have named five. A candidate you reject, or cannot make
    deliverable, does not count: take the next best and try again, until five are named or no candidate worth
    reading is left. Never read a candidate only to list it: an unread candidate is not in `review.json`, and
    `candidates.json` says how many exist.
    The cap is for the run only: a use case the user asks for later is added (see On-demand), never by
    demoting one of the five.

## Modes

| Mode | When | Ends with |
|---|---|---|
| **Assessment** | Dispatched by `../SKILL.md` after the other analyses, once the parent has run `scai assessment waves` | `review.json` checked, JSON return with the use cases named |
| **On-demand** | Someone asks for the use cases of a workload, or for one around something | The same method, aimed at what they gave (see below), presented in chat |
| **Explain** | Someone asks about a use case already found: "tell me more about the business use case X", or any question about it | An answer in chat from the files already written; no new discovery run (see below) |

## Method

Read [references/method.md](references/method.md) before the first run. In short:

**0. Scan and run.** Run discovery. It writes `candidates.json`, whose `workload` block is the quick scan.

```bash
scai assessment use-cases discover
```

It reads the CUR in full, under a minute on a 97,000-unit project, and prints the file it wrote and how many
candidates of each type. If it fails with an `ASM` code, return `error` with the code and suggestion; do not
continue by hand.

**1. Know what you are dealing with.** Read the `workload` block: dialect, source folders and extensions,
databases and schemas, how many units of each kind, how many missing, whether it holds ETL and BI. The
config flags (`has_etl_code` and so on) are hints; `found` shows what the CUR really holds. When they
disagree, believe the CUR and say so. Look at database and schema names for subject areas.

**2. Understand the CUR's problems before trusting it.** Read the `health` block: anomalies and ambiguous
references. Translate each into what it means to this user (`references/method.md`). Do not list raw ids.

**3. List the candidates.** Never read `candidates.json` whole; it can be tens of megabytes. Use
`scai assessment use-cases list` for sorted, filtered summaries (`--type`, `--sort`, `--schema`, `--token`,
`--flag`, `--min-endings`, `--unreviewed`, `--limit`) and `list --id <id>` for one candidate in full. Group the
list by subject area (schemas, name tokens) before choosing what to review.

**4. Review like a migration engineer.** Candidates are leads: start where they point, then decide what the
use case really is. Adopt a candidate when its edges are right. When it is cut in the wrong place, bundles two
jobs, or only holds part of one, or when you read a job no candidate shows, define the use case yourself
(`preview`, then a `definition` in `review.json`; `references/method.md`, "Define the use case yourself").
Sample the estate; do not just take the biggest. Stop as soon as you have named five; a candidate you
reject or cannot make deliverable is replaced by the next one, it does not use up one of the five: up to 2 big ones if they exist (`--min-members 500`), at least 2 medium ones (`--min-endings 5
--min-members 50 --max-members 500`), and the rest by evidence, spread over schemas. Read what they do: the source
of their processes (`scai assessment api source`), the ETL elements, the names of what they write. Decide
`useCase`, `rejected` or `listed`; stop reading once you have named five (fewer when the workload has fewer, or none is left worth reading), even when
more candidates look promising.
Never name a candidate whose narrative has to say it also holds other flows: find the smaller candidate for the one
job, or list it. Never name one that is not deliverable (the test in `references/method.md`): say what it needs. Split or merge candidates when the evidence says one group is two jobs or two are one. See
`references/method.md`.

**5. Resolve what you can.** For each ambiguous reference inside a candidate you reviewed, look for evidence
(the schema the same mapping writes, the SQL, the other tables it reads). Resolve with it, or mark `askUser`.

**6. Write `review.json`, build, and check it.**

```bash
scai assessment use-cases build   # only when review.json holds a definition
scai assessment use-cases check
```

`build` computes the use cases you defined and writes `built.json`; run it again whenever a definition
changes. `check` prints every problem, one per line, and exits 1 while there is any. Fix every problem it lists, at most
three rounds. The format is in
[references/review-format.md](references/review-format.md).

**7. Present.** In this order: the workload; the use cases you named, grouped by subject area; the other
potential use cases;
the CUR problems and ambiguous references in plain language; and a line saying the user can ask about any
use case ("Tell me more about the business use case <a name you gave>"), to explore more of the list, or for a
focused search ("find the use case around X").

## On-demand: a use case around something

When the user names a report, a process, an object or describes a use case, put it first:

1. Find it with `api units --name`, `--schema`, `--similar-to`; read what you found.
2. Find the candidates that contain those units (`scai assessment use-cases list --id`, or search `memberIds`).
   If one is the use case, adopt it. If none is, or the one you find is cut in the wrong place, define the use
   case with the unit as a seed (`scai assessment use-cases preview --seed ID`, widen with `--depth`, narrow
   with `--stop-at` and `--exclude`), and say that it was not one of the candidates.
3. Review it as in step 4 and show what you found: what it does, where it ends, its size, what it still needs
   and its open questions. Do not write anything yet. Then ask what to do with it (see Ask what to do next).
4. When the user chooses to add it, write it to `review.json` as a `useCase` with `addedAt` set to the current
   UTC time (`date -u +%Y-%m-%dT%H:%M:%SZ`). There is no cap on added use cases and none of the five is
   demoted: the one with `addedAt` is not counted toward five. The pages list added use cases first, newest
   first, like a queue, then the rest by name. That is the order they were asked for, not a ranking.
   Run `scai assessment use-cases check` as in step 6. An added use case that was `listed` or `rejected` before changes its
   entry in place; keep its other fields.

Ask one question only when two different things match and the request does not say which.

## Ask what to do next

In on-demand and explain mode every answer about a use case ends with a question that has options, asked
with the host's multiple-choice question tool (in a host without one, a numbered list in the message). Never end
with an open "want me to…?" line, and never wait for the user to guess what they can do. The options are:

- **A use case found for them, not yet on the list:** add it to the use cases; tell me more about it (open
  questions, what it needs, what it overlaps); find another; change it (wider, narrower, other seeds); no thanks.
- **A use case already on the list:** tell me more (its open questions, a part of it); look at another use case;
  find or define one around something I name; done.

Add the use case only after the user picks "add"; no answer, or "no thanks", leaves `review.json` as it is.
The question is not asked in assessment mode, which never asks.

## Explain: tell me more about a use case

When the user asks about a use case already found (by its name, or any part of it), answer from the files the
last run wrote. Do not run `scai assessment use-cases discover` again unless `candidates.json` is missing.

1. Find it: `scai assessment use-cases list --use-case "<words from its name>"`. It prints a briefing: the review (narrative, evidence, open questions), counts, where it ends, its entry jobs and
   processes, its stages, what it still needs (`gaps`: missing, shared, tables nothing loads, parameterized names,
   copied mappings) and the use cases it overlaps. When several names match, it lists them and exits 1: ask
   which one.
   When none matches, look through `review.json` (`listed` and `rejected` entries have reasons) or treat the
   request as a focused search (above).
2. Answer what was asked, in plain words, from the briefing. For what the briefing does not hold (what a job
   does, what feeds a table, why an object is missing), read it: `scai assessment api source`, `units --id`,
   `neighbors` (`../cur-api/SKILL.md`). Name objects by their names, never by ids.
3. "Tell me more" with no other question gets: what it does and the evidence for it; where its data ends up;
   its size (objects, jobs, stages); what it still needs before it can migrate, each in one line with what to do
   (provide missing objects, resolve parameterized names during migration, skip copies of mappings, load the
   tables nothing loads); the use cases it overlaps; and its open questions. End by offering to go deeper on
   any part, as the options of Ask what to do next, not as an open line.

Never change `review.json` to answer a question. Rename, merge, reject or name another use case only when the
user asks, then run `scai assessment use-cases check` as in step 6.

## Return (assessment mode)

```json
{
  "sub_skill": "business-use-cases",
  "status": "ok | error",
  "output_json": "<project_dir>/artifacts/assessment/use-cases/review.json | null",
  "summary": "<candidates found, reviewed, use cases named, rejected, to confirm>",
  "workload": {"dialect": "", "etl": true, "bi": false, "units": 0, "missing": 0},
  "use_cases": [
    {"name": "", "purpose": "<one sentence>", "objects": 0, "status": "confirmed | proposed",
     "confidence": "high | medium | low", "missing": 0, "open_questions": 0}
  ],
  "candidates": {"ending": 0, "report": 0, "batchUpdate": 0, "reviewed": 0},
  "context": {"reviewed": ["scheduler"], "not_provided": ["usage"], "unusable": []},
  "health": {"anomalies": 0, "ambiguous_references": 0, "ask_user": 0},
  "error": "<message> | null"
}
```

`use_cases` holds every use case you named, copied from `review.json` and `candidates.json`, never retyped
from memory. `status` is `ok` only when discovery ran, `scai assessment use-cases check` reports no problem,
and at least one use case is named. Return `error`, with the reason, when discovery failed, a step was skipped
or the check still fails after three rounds.

## Downstream

The HTML report's **Use cases** tab (`generate_multi_report.py --use-cases-dir`, by default this folder) and
the dashboard's Wave planning page read `candidates.json`, `built.json` and `review.json` and nothing else for use cases.
Size-based `scai assessment waves` still assigns every deployable object a wave; it does not read
`review.json`.

## Reference

- [references/method.md](references/method.md): how to read the workload, the CUR's known problems, how to review a candidate, resolve a reference, read ETL, use context files
- [references/review-format.md](references/review-format.md): `review.json`, field by field, and how to present
- `../cur-api/SKILL.md`: the API every query here goes through
- `references/sql-agent-jobs.sql`: the read-only `msdb` query the parent hands out when SSIS users will provide their Agent jobs later
- `scai assessment use-cases discover` (writes `candidates.json`), `list` (looks through it, briefs a use case with `--use-case`), `preview` (tries a use case you define, without saving), `build` (computes the ones in `review.json` into `built.json`), `check` (validates `review.json`); `scai assessment use-cases <command> --help` for every option
