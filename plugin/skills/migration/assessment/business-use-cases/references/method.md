# Method

How to find and review use cases in a workload. [../SKILL.md](../SKILL.md) has the definition and the
rules; this is the working detail.

## What discovery gives you

`candidates.json` (read it through `scai assessment use-cases list`):

| Block | Holds |
|---|---|
| `workload` | `sourceDialect`, `config` (what the plugin recorded), `found` (what the CUR holds: `etl`, `bi`), `reports` (assessment report files, `etlElements` path), `source` (extensions, top folders, BI files), `cur` (units by kind and type, missing, out of scope, databases and schemas) |
| `health` | `anomalies[]` (kind, count, ids, `reading`, `whatToDo`) and `ambiguousReferences[]` |
| `units` | Name, schema, database, kind and type of every candidate's defining units, processes and hubs |
| `hubs` | The rule grouping used to set units aside (`endings` compared, `floor` of endings a unit had to feed, `share` and `minimum` it came from) and `setAside[]`: every unit set aside with its `role` (`job` or `data`) and how many endings it `feeds`, the most first |
| `candidates[]` | `id`, `type`, `definingUnitIds`, `memberIds`, `stages`, `processIds`, `hubIds`, `gaps`, `closure`, `absorbedIds`, `groupReason`, `features`, `flags` |

`stages` is every member and every shared object (`hubIds`) in dependency order, as a wave of its own: stage 1 holds what depends on nothing else in the candidate and each later stage depends only on earlier ones (a cycle shares one stage). It does not read or write the CUR's `planning` block, and the dashboard shows it as the use case's deployment plan.

**Completed candidates.** Members are not only what feeds the endings: discovery adds what has to
deploy with them. A workflow brings every mapping it runs (and a mapping brings its workflow), a job brings the
tables it writes (as leaves: their other writers and readers are not followed), and what each added job reads
comes in upstream. Endings are found again over the completed set, so a workflow's other mappings put their
own endings into the candidate, and an ending group whose endings all sit inside a larger group is absorbed
by it (`absorbedIds`; its review, if any, no longer matches a candidate). The id stays the one from the first
endings. `closure` says how many objects were added and whether the 4,000-member cap stopped it.
`gaps` says what the candidate still needs from outside: `missing` objects the project lacks, `shared` objects
it reads (hubs), tables no job in the project loads (`noLoader`, ids in `noLoaderIds`), and objects whose name is
only known when the job runs (`parameterized`, ids in `parameterizedIds`: a `$$SCHEMA` or `#DBNAME`, as ETL tools such
as Informatica leave them). Those stay members, they are not dropped: the dashboard and the HTML report flag them and
say they are resolved during migration. `duplicates` (ids in `duplicateIds`) counts mappings that copy another
mapping: same name and same targets in a sibling folder whose name is the original's plus a suffix (`me_MMCO_test`
next to `me_MMCO`). Copies stay members and are only flagged.

**Flat files.** `gaps.flatFiles` counts the flat files the candidate's ETL jobs read or write, and `list --id` lists
them in `flatFiles` (`name`, `direction` `source` or `target`, and `in`, the job). A file is not a CUR object, so it
is never a member, a stage or a missing object, and discovery only finds it where the `ETL.Elements` report
names one: an SSIS Flat File source or destination, an Informatica source or target definition of type Flat File.
`name` is the component's or definition's name, not the file's path. The dashboard and the HTML report show a
yellow warning: the user has to define how Snowflake receives or delivers each file. Discovery does not say how.
You give the context; see Flat files under Review the candidate.

**Overlaps.** A candidate of 100 or more members lists in `overlaps` the other such candidates that hold at least
half of its members (`id`, `shared`, `share`, up to five, most shared first). Nothing is
merged. The use case page and the HTML report say "It shares 79% of its objects with X" for the ones the review
kept as use cases, so a near-duplicate is visible. When you name use cases, prefer candidates that do not overlap.

Candidate types:

- **ending**: endings grouped by what feeds them. Members are everything upstream of them, hubs aside. The
  defining units are the endings.
- **report**: a BI unit and everything it reads. The defining unit is the report.
- **batchUpdate**: an entry-point job (nothing calls it) that changes tables other processes read and that no
  ending group or report already holds. It may read other objects as well as write. Cycles and in-place
  updates land here. `entryIds` is the job; `outputIds` are what it changes, and they are its defining units
  and endings. Its members are what it takes to run it: the job and what it runs and reads, the jobs that load
  the tables it changes, and what those read. What reads the changed tables (views, reports) is not followed:
  it consumes the result and belongs to the use case that builds it. Say in the narrative which loads feed it.

`features` are facts: `counts` (endings, members, processes, dataObjects, missing, ambiguous), `schemas`,
`databases`, `nameTokens`, `hasBi`, and for ETL `etl` (mappings matched in `ETL.Elements`, element count,
`overrideSql`, `partial`, `notSupported`, subtypes).

Flags: `missing` (an ending is a missing object), `selfRead` (an ending is read only by the process that writes
it: an upsert or incremental load, still an ending), `passThrough` (an ending is a view over one object:
usually an interface to it), `ambiguous` (a member is a missing object a present one might match).

**How endings are grouped.** Endings that share most of what feeds them, weighted by how specific each unit
is, form one candidate. A unit that feeds a large share of all endings is a hub and is set aside when
comparing: it is not a member, its own upstream is not followed, and the hubs a candidate reads directly are
in `hubIds`. They are still required to run it. Remember them when you judge readiness: a use case that needs
a hub needs the hub's loader too.

**The hub cutoff is a lens, not a verdict.** It is a number discovery chose (`hubs.floor`): without it one shared
table or one job that writes dozens of tables merges everything into a single candidate. Read `hubs.setAside` before
trusting a candidate's boundary. A `data` hub with a few hundred endings is usually a calendar or control table. A
`job` hub is often the use case: a package that writes 65 tables and sits in `hubIds` of its own endings is the
driver, and its candidates come out in pieces. When a hub looks like that, define the use case around it (`seeds`:
the job) instead of adopting the pieces. `list --id` shows each shared unit's `role` and `feeds` and the `hubRule`. A very large candidate (hundreds of endings with identical upstream) is
usually one process writing many tables, such as a reference-data load. It may be one use case or a sign the
process is a generic loader; read it before deciding. When a large candidate spans several schemas (a sandbox
with hundreds of scratch tables is the usual case), `features.schemas` and `nameTokens` show its sub-areas:
review the part you can name, say what else it holds, and do not name a whole sandbox as one use case.

## 1. Read the workload

Start where a person would: what is this? From `workload`:

- Dialect and `cur.byKind`: how much SQL (`databaseObject`, `script`), ETL (`etl`), BI (`custom`).
- `found` against `config`. A project often says it has no ETL while the CUR holds a thousand ETL units
  (the flag was never set). Trust the CUR. Say what you found and that the recorded setting was different.
- `source.folders` and `source.biFiles`. Power BI and Tableau files in the source with no `custom` units
  means the BI layer was not converted: say it, and that reports would show which outputs matter.
- `cur.databases` and `cur.schemas`: the subject areas. Names like `SALES`, `HR`, `FIN` tell you what the
  business does. Note the schemas that hold only staging or reference data.
- `cur.missing` against `cur.units`: a high missing ratio means an incomplete drop.

Then check the plugin config's context if present (`workload.config`): ETL platform, whether BI exists.
Optional inputs the user provided (scheduler export, SQL Server Agent jobs, query logs) are in the dispatch
context; see "Context files" below.

## 2. The CUR's problems, in plain words

The CUR is built by a deterministic converter and is wrong in known ways. Each `anomalies[]` entry has a
`reading` and a `whatToDo` written for a customer. Group them, give counts and two or three example names
(look the ids up in `units` or with `api unit`), and say what the user should do. Do not paste ids.

| Kind | What it usually means |
|---|---|
| `processWithoutEdges` | Code that connects to nothing: its objects are missing from the drop, or something outside runs it |
| `processOnlyMissing` | Every object it uses is missing: its flow cannot be traced |
| `viewOverNothingPresent` | A view whose inputs are all missing or unrecorded |
| `selfFedEnding` | A table loaded by code that reads only that table: the real source is outside the drop |
| `runtimeParameterName` | A name with a run-time parameter (`#DBNAME`, `${db}`): the converter cannot tell which object |

A process with no downstream is **not** an ending and not a use case. Something is wrong or missing: it is
one of the above. Say so.

## 3. Ambiguous references

ETL source files often hold only the object name (`SELECT * FROM TABLE1`); the database and schema come from
the ETL platform at run time. The converter cannot match that to `DB.SCHEMA.TABLE1`, so it records a missing
stub. Meanwhile `DB.SCHEMA.TABLE1`, `DB.SCHEMA2.TABLE1` and `DB.SCHEMA3.TABLE1` may all be present.

`health.ambiguousReferences[]` lists missing data objects with `status`:

| Status | Meaning | What to do |
|---|---|---|
| `ambiguous` | Two or more present objects have the bare name | Find which one the process means, or ask |
| `singleMatch` | Exactly one present object has the name | Probably the same object. Confirm with evidence before saying so |
| `unmatched` | An unqualified name no present object matches | Truly missing, or in a schema not delivered. A missing object the use case needs |

A qualified missing object that matches nothing is simply missing; it is not listed.

In ETL (an SSIS package, an Informatica mapping) a name-only reference cannot be resolved from the code at all:
the database and schema are set in the ETL platform's connection configuration, which the project does not
hold. Say so in the narrative, and do not call the object "wrong" or "missing code". The dashboard and the HTML
report give the same explanation in red on the use case. Resolve one only with the evidence below; otherwise it
is a question for the user, who can read the platform's connection settings.

**Evidence you may use to resolve one**, in order of strength, each written into the review:

1. The same mapping or script writes to a schema (`api edges --from ID --type write`), and one candidate
   lives there.
2. The source SQL names the schema, or a sibling statement in the same file does (`api source`).
3. The other tables that same process reads all live in one schema, and one candidate is in it.
4. A parameter value or folder name in the ETL (`parts`, `ETL.Elements` full names) names the target.

Name similarity alone is not evidence: `api units --similar-to` finds candidates to examine, not answers.
With no evidence, mark `askUser` and say what to ask ("which schema does mapping M_X load: SALES or HR?").
Never write the resolution back to the CUR; it lives in `review.json` only.

## 4. Review a candidate

The goal is five well-understood ideas, not every use case: name five, never more (a use case the user asks for
later is added on top of them: `addedAt`). The estate holds many more, so sample it instead of taking the biggest:
stop as soon as you have named five. Only named use cases count toward the five: when a candidate is rejected or turns out not to be deliverable, take the next best one and try again. Never read a candidate only to list it: the other candidates stay unread, and the count in `candidates.json` tells the reader how many exist.

- **Up to 2 big ones, if they exist.** Over about 500 members (`list --min-members 500`). A big candidate is often a
  whole subject area, so it is only worth naming when you can say what one job it does.
- **At least 2 medium ones.** 5 or more endings and about 50 to 500 members
  (`list --min-endings 5 --min-members 50 --max-members 500`). This is where most use cases live: a
  report family, a load with its marts, a feed.
- **The rest by evidence**, spread over schemas and subject areas, so the five do not all come from one corner.

A candidate under 5 endings is almost never a use case on its own (an ending and its loader). Do not read them unless
the user asks for something they hold. For each candidate you read:

1. Look at the defining units and tokens: what do the names say?
2. Read the processes. `scai assessment api source --id ID`: the header comment, what it reads, what it
   writes, the business rule. For ETL, read the mapping elements: source qualifiers (and `overrideSql`),
   lookups, joins, targets. `api parts --id ID` lists the pieces of a workflow.
3. Decide:
   - **useCase**: you can say what job it does. Name it, write the narrative, state the status and
     confidence.
   - **rejected**: not a use case, with the reason. Examples: staging copy of another candidate, scratch
     or temp, test, a generic loader whose purpose you cannot state, a pile of unread data nothing loads.
     Housekeeping is never a use case: an environment refresh ("copy production tables to pre-prod"), a purge,
     a space clean-up, a retention job, a job that only deletes or empties tables. It writes or deletes tables that
     belong to other flows, so it looks like it changes many things and pulls unrelated flows into any group it
     touches. Reject it, and when a use case you define reaches one, put it in `exclude`.
   - **listed**: plausible but not enough evidence to name, or one more than the five you name. It stays in the
     list for the reader, who can ask to look at it.
   **The number of jobs says nothing about a use case.** One package, one procedure or a dozen can deliver a
   business result. Never rank, compare or recommend use cases by how many jobs or packages drive them, never
   call one cleaner or simpler for having a single job, and never give that count as a reason to pick or skip a use
   case (it is only a size, like objects). Candidates are often built around one job because discovery starts
   there; a result that several jobs deliver together (a staging load and the mart it feeds, a daily and a monthly
   build of the same fact) is one use case: look for jobs that write or read the same tables as the candidate and
   define the use case over all of them.
4. Split or merge when the evidence says the grouping is wrong. A candidate that holds two unrelated jobs
   (your narrative would have to say it "also sweeps in" other flows): do not name the bundle. Look for a
   smaller candidate for the job you can name (`list --schema`, `--token`), or mark this one `listed` and put the
   other job in `openQuestions`. Two candidates that are one job: name the larger as the use case, and reject the other
   with `mergedInto` set to the larger one's id and the reason "part of <name>". Do not edit `candidates.json`.

### Is it deliverable?

A use case is only a good candidate if a user could take all of its objects, migrate them to Snowflake and run
the job there. Judge it from the graph discovery gives you, a snapshot of what the project holds, against the
scope the user handed over: the kinds in `workload.found` (SQL, ETL, BI, and whatever else). Take the members
and the shared objects (`hubIds`, listed in `list --id` under `shared`) together as the thing to migrate, then
walk it:

1. **What it reads.** Every table, view or file the job reads is a member, a shared object, or an input. An
   input is raw data that comes from outside: a source system's tables, an extract file, reference data. It is
   migrated as data, not as code, so it does not make the candidate incomplete. Say where it comes from.
2. **Who writes it.** For each object nothing writes (`gaps.noLoaderIds`, and `missing`), decide what it is:
   - **A source**: raw or reference data with no producing code in any project (a vendor schema, an `APPS`
     or `PER_*` table, a landing table fed by another system). It is an input to provide. Fine.
   - **A hole**: something the project's own code should have produced, and the producer is not in the drop.
     Signs: it is derived or a work table (a driver or list of rows to act on, a summary, an extract), sibling
     objects of the same family are written by code you can see, a header or comment says another job builds
     it. The candidate is **not deliverable** until that job is found.
   - If you cannot tell, it is an open question: ask for it and do not name the candidate until it is answered.
3. **What runs it.** The jobs in the candidate and the writers of its tables and shared objects must be in the
   drop and in scope. A shared job that writes the candidate's tables is part of what has to migrate: check
   it with `api edges --to ID --type write`.
4. **Ordering and runtime names.** Stages must exist (`stages`), and names resolved when the job runs
   (`parameterized`) need a value the user can give: ask.
5. **What the scope leaves out.** If the user gave SQL and ETL and not orchestrators or BI, do not fail the
   candidate for a missing scheduler or report. Say what the picture suggests and label it a guess: step-numbered
   scripts with checks that skip a run suggest a nightly schedule; summary tables named for a dashboard
   suggest a BI consumer. Never present a guess as fact.

Write the verdict in the narrative in plain words: what has to be provided, and what is a guess. Then:

- **Deliverable**: name it (`useCase`). List the inputs the user has to provide in `openQuestions` or the
  narrative.
- **Not deliverable, and the missing piece could be found or supplied**: do not name it. Mark it `listed` and
  put what it needs in your summary to the user, so they can supply it.
- **Not deliverable and nothing could complete it** (scratch, a copy, an orphan): `rejected`, with the reason.

**Status.** `confirmed`: evidence from outside the structure. A report reads it, the scheduler runs it, the
usage summary shows its output being read, or the user said so. `proposed`: structure and names only.
Never confirm from names alone.

**Confidence.** `high`: you read the code and the purpose is stated there. `medium`: the code and names agree
but no business statement exists. `low`: inferred from names or from a thin read.

**Narrative.** What the job produces, who or what consumes it if known, what feeds it, in language a
business reader follows. Mention the missing objects it needs and the hubs it reads. If it has flat files (`gaps.flatFiles`), say so too (see Flat files). Say "not stated" for
audience or purpose the evidence does not show. Two use cases must not share a sentence.

### Flat files

When `list --id` shows `flatFiles` (or `gaps.flatFiles` is above 0), write in the narrative what the user needs
in order to plan them, from what you read in the job's source (`api source`) and its `ETL.Elements` rows:

- which job reads or writes each file, and whether it is an input (source) or an output (target);
- what the file seems to hold and its shape when the source states it (delimiter, header row, columns, a
  fixed layout), and where its content comes from or goes to if the job shows it;
- what the user has to decide, in plain words: how the file reaches Snowflake (loaded from a stage, loaded by a
  pipe) or leaves it (unloaded to a stage, picked up by another system), and who owns that.

Describe; do not choose for them. Do not copy a connection string, a host name or a credential: say "a
file on a shared folder", not the path. If the source does not state something, write "not stated". A file is
an input the user has to provide, so a use case that reads one is deliverable once they say how they will
provide it; list that in `openQuestions`.

### Define the use case yourself

Candidates are leads. Discovery groups endings by shared upstream, so it cuts where the graph is dense, not
where a job ends. A migration engineer reads a few jobs, sees what they do, then decides where the use case
starts and stops. Do the same when:

- a candidate bundles two jobs, or stops short of one (a masking job whose driver builders sit in another group);
- you read a job, an ending or a report that no candidate is built around;
- the user asks for a use case around something and the candidates around it are the wrong shape.

You give `scai` a definition. It never takes a list of members from you: it computes them from the graph, so
the counts, the stages and the gaps stay facts.

Where the use case ends is computed too, not taken from the seeds: its `definingUnitIds` are the data objects
in it that nothing reads (its endings), and none when it has none. The page's "Where the flow ends" shows those,
so a use case seeded by jobs does not claim to end in its own jobs.

| Field | Meaning |
|---|---|
| `seeds` | What the use case is built around: its entry jobs, its endings, its report. At least one |
| `depth` | How many steps from the seeds to reach. 0 is the seeds alone; 1 adds what they read, write and call; 2 the same again from those. Without it, everything the use case needs is followed, up to 4,000 objects |
| `stopAt` | Units that are inputs, not part of this use case: shared control tables, calendars, lookups, or the output of another use case. They are members, and nothing behind them is followed |
| `exclude` | Units that belong to another use case: never members, and nothing behind them is followed |

Unlike a candidate, a definition sets no hub aside. A calendar or control table that feeds everything comes in
with whatever is behind it unless you put it in `stopAt`.

Loop:

1. Choose seeds from what you read. `scai assessment use-cases preview --seed ID [--seed ID ...] --depth 1`
   prints the use case as `list --id` does: counts, stages, gaps, the units. Nothing is saved.
2. Read what came in. Is every job there that has to run? Is anything there that is another use case? Widen
   with `--depth 2`, or add seeds (a builder job of a table the use case needs). Narrow with `--stop-at` for
   inputs and `--exclude` for other use cases. A capped closure (4,000 objects) means the boundary is missing.
3. Run the deliverability test above on what you have. A hole in the gaps is a seed to add or a reason not to
   name it. A use case that cannot be completed is not named.
4. Save it: a `useCase` in `review.json` with an id of your own, `u-` and lowercase words joined by dashes
   (`u-gdpr-anonymisation`), the `definition`, and the name, narrative, status and confidence as for any use
   case. Then `scai assessment use-cases build` and `check`. `build` writes `built.json` and exits 1 if an id
   is unknown or the closure is capped. If you change the definition, build again.

The five-use-case cap counts defined use cases too.

## 5. Reports and batch updates

A `report` candidate: read what it shows (`api unit --id ID --include source-meta`), its members are what
must migrate for it. It is almost always a use case; name it for the report.

A `batchUpdate` candidate: read the job. If it updates tables in place, rolls a load, or maintains a
registry, it is a use case about that table ("keep the accounts balance current"). If it is housekeeping
(purge, log rotation, statistics), reject it as housekeeping, with the reason. Its outputs are read by other
processes, so say which.

## 6. Context files

The dispatch may carry paths to a scheduler export (Control-M, Autosys, crontab, Airflow), SQL Server Agent
jobs, or a usage summary. Read them in place, never copy them. Use them for evidence only:

- A scheduler or Agent job that runs a candidate's workflow or package is evidence it is real, and that it
  runs at that cadence: `status: confirmed`, with the job's name as evidence.
- A usage summary that shows an ending being read, or not, confirms or weakens a candidate.
- Never copy a command, password, connection string or host name into any output. Job names and counts are
  fine.
- A context file never creates a candidate. If a job runs something that is no candidate, say that in
  `openQuestions` or in the presentation.

Record in the return which kinds were reviewed, which were not provided and which were unusable.
