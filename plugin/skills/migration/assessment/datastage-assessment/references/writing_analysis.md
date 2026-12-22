# How to Write DataStage Job Analysis

This guide defines how to write comprehensive, actionable AI analysis for IBM DataStage jobs being assessed for replatforming to dbt projects in Snowflake.

---

## Context: Snowflake AIM for Data Warehouses Replatform

Snowflake AIM for Data Warehouses replatforms IBM DataStage jobs to dbt projects in Snowflake:

| DataStage Component | Snowflake Target | Technology |
|----------------------|------------------|------------|
| **Sequence job (Control Flow)** | Orchestration SQL and [Snowflake Tasks](https://docs.snowflake.com/en/user-guide/tasks-intro) | Snowflake Scripting |
| **Parallel job (Data Flow)** | dbt models | dbt project running on Snowflake |
| **Job activity** | A step that runs the parallel job's dbt models | Orchestration layer |
| **Parameter sets** | dbt variables and Task parameters | dbt `var()`, Snowflake Scripting variables |

### The review entry

Each sequence job is one entry, reviewed with every parallel job it runs. A parallel job no sequence runs is an entry of its own. A child sequence is its own entry: name it in the parent's analysis, but do not analyze its jobs there.

### Critical Understanding

**Every job will be converted**, but the analysis must identify external connectivity requirements.

dbt projects on Snowflake cannot directly connect to external sources: data must already exist in Snowflake. So:
- **Ingestion entries** require attention to identify external connector solutions
- **Entries whose parallel jobs transform data already in the warehouse** have straightforward conversion paths
- **Mixed entries** require analysis to separate what converts directly from what needs connector solutions

### External Connector Solutions

When an entry ingests from external sources, identify the source type and recommend appropriate solutions:

| Source Type | Recommended Solution |
|-------------|---------------------|
| **Cloud Services** (Salesforce, ServiceNow, etc.) | Snowpark Python connectors, Fivetran managed connectors |
| **APIs / REST endpoints, XML or web services** | Snowpark Python with External Access Integration |
| **File-based** (sequential files, CSV, XML from cloud storage) | Snowpipe, External Stages |
| **File-based** (local/network shares, SFTP drops) | Snowflake Openflow, custom orchestration |
| **External databases** (Oracle, DB2, Teradata, SQL Server not being migrated) | Fivetran, Snowflake Openflow, Airflow with custom operators |

---

## Your Task

Using the `scan-package` output and the source DSX files it names, write an AI analysis that:

1. **Classifies** the entry based on its actual logic, purpose and data flow patterns
2. **Describes** the entry's structure, sources, targets, and logic
3. **Identifies** external connectivity requirements and recommends connector solutions

---

## What to Read from DSX Files

A DSX export is a text file of `BEGIN DSJOB` / `BEGIN DSRECORD` blocks. Each record has an `OLEType`, and a stage record a `StageType`.

### Sequence job (Control Flow)
- `OLEType "CJobDefn"` — the job itself; its `JobType` tells a sequence from a parallel job
- `CJSJobActivity` — runs a parallel job or a child sequence (its `JobName` names it)
- `CJSExecCmdActivity` — runs a shell command (custom code, HIGH complexity)
- `CJSRoutineActivity` — calls a server routine, often DataStage BASIC (custom code)
- `CJSMailActivity` — sends a notification
- `CJSUserVarsActivity` — sets variables for later activities
- `CJSSequencer`, `CJSCondition`, `CJSStartLoopActivity` / `CJSEndLoopActivity` — control flow and loops
- `CJSExceptionHandler`, `CJSTerminatorActivity` — failure handling
- `CJSActivityInput` / `CJSActivityOutput` and their triggers — execution order and conditions

### Parallel job (Data Flow)
- `OLEType "CCustomStage"` records with their `StageType`:
  - Database connectors: `OracleConnectorPX`, `DB2ConnectorPX`, `TeradataConnectorPX`, `ODBCConnectorPX` — read the `XMLProperties` for the connection, the table and any `SelectStatement` or user SQL
  - `PxSequentialFile`, `PxDataSet`, `PxFileSet` — files (a `PxDataSet` is DataStage's own staging format)
  - `CTransformerStage` — derivations and constraints (look at the `CTrxOutput` derivations)
  - `PxJoin`, `PxLookup`, `PxMerge` — joins and lookups
  - `PxFilter`, `PxSwitch` — row filtering and routing
  - `PxAggregator`, `PxSort`, `PxRemDup`, `PxPivot`, `PxFunnel`, `PxCopy` — reshaping
  - `PxChangeCapture`, `PxChangeApply`, `PxSurrogateKeyGenerator` — CDC, SCD and key patterns
  - `XMLStagePX`, `JavaStagePX`, `PxBuildOp`, `PxCustom` — custom code or external formats (HIGH complexity)
- `CCustomInput` / `CCustomOutput` — the links between stages, and so the data flow
- `CParameterSet` — parameter sets the job reads (connections, schemas, file paths)

---

## Classification Categories

### Data Transformation

**Definition:** Processes data that already exists within the data platform, applying business logic to move data between internal layers.

**Classification Requirement:** You MUST analyze all available entry information to classify as Data Transformation. Base your classification on concrete evidence found in:
- The connector stages and the schemas and tables their `XMLProperties` name
- Transformer derivations and constraints
- Join, lookup and aggregation stages
- The parameter sets that resolve connections and schemas

**Why classify as Data Transformation:**

An entry is Data Transformation when the primary purpose is to **transform, enrich, aggregate, or restructure data** that is already inside the data warehouse ecosystem. **Both source and target are internal database objects**: no external system connectivity is required.

This classification applies when you observe:

1. **Internal-to-internal data movement:** connector stages read and write warehouse tables on the same platform being migrated.
2. **Business logic in the parallel jobs:** Transformer derivations, lookups against dimension tables, aggregations, SCD patterns with change capture.
3. **Dimensional modeling patterns:** jobs build dimensions, fact tables or aggregation layers.
4. **No external connection indicators:** no files, web services or databases outside the platform.

**Conversion outcome:**
- Parallel jobs → dbt models
- Sequence → Snowflake Tasks running the dbt models
- **Excellent conversion candidate**

---

### Ingestion

**Definition:** Extracts data from external sources into the data platform.

**Classification Requirement:** You MUST analyze all available entry information to classify as Ingestion. Look for evidence in file stages (`PxSequentialFile`, XML stages), connectors pointing at systems outside the platform, Java stages calling services, and sequences that wait for or fetch files with exec commands.

**Why classify as Ingestion:**

An entry is Ingestion when the primary purpose is to **bring data INTO the data platform from an external source**: files, APIs, FTP servers, external databases, or cloud services.

This classification applies when you observe:

1. **External source connections:** connectors to databases not being migrated, or web service and Java stages.
2. **File-based sources:** sequential file, file set or XML stages reading files.
3. **Minimal transformation logic:** the parallel jobs mostly move data with type conversions.
4. **Exec commands that fetch or move files before the jobs run.**

**Conversion outcome:**
- Sequence → Snowflake Tasks
- Parallel jobs → dbt models, but external sources need connector alternatives
- **Requires external connector solution** — identify the source type and recommend an approach
- Pure ingestion entries may be better served by dedicated connector solutions than by converted output

---

### Configuration & Control

**Definition:** Orchestrates processes, manages metadata, or performs system operations without directly moving business data.

**Classification Requirement:** You MUST analyze all available entry information to classify as Configuration & Control. Look for sequences dominated by routine, exec command, user variable, mail, condition and loop activities, few or no parallel jobs, and job activities that only run other sequences.

**Why classify as Configuration & Control:**

An entry is Configuration & Control when the primary purpose is to **coordinate, orchestrate, or manage other processes** rather than move or transform business data directly.

This classification applies when you observe:

1. **Sequence-level orchestration:** job activities chained with sequencers, conditions and loops, or a master sequence running child sequences.
2. **Exec commands and routines:** shell commands for file management, cleanup or triggers; BASIC routines for audit and control tables.
3. **No or only utility parallel jobs:** the value is in the orchestration logic.
4. **Notifications and exception handling:** mail activities, exception handlers and terminators.

**Conversion outcome:**
- Sequence → Snowflake Tasks with procedural Snowflake Scripting
- Exec commands and routines → stored procedures or external orchestration
- **May require Airflow** for complex orchestration patterns

---

### Mixed: Ingestion + Transformation

**Definition:** The entry both ingests from external sources AND applies significant transformations.

**Classification Requirement:** You MUST analyze all available entry information to classify as Mixed. Look for evidence of both external source connections and significant business logic (Transformer derivations, joins, lookups, aggregations) within the same entry.

**Why classify as Mixed:**

An entry is Mixed when it **combines ingestion and transformation**. This is common in DataStage designs where one sequence runs an extract job from an external source, then the jobs that cleanse, transform and load it.

This classification applies when you observe:

1. **External sources feeding transformation logic:** parallel jobs read external sources and apply significant logic before writing.
2. **Parallel jobs with different source types:** some read external sources, others staged warehouse tables or data sets.
3. **Extract then transform:** the sequence lands external data in a data set or staging table, then later jobs transform it.

**Conversion outcome:**
- **Partial candidate** — transformation portions convert, ingestion needs an alternative
- Recommend architectural separation: ingestion via Fivetran/Openflow/Snowpipe, transformation via dbt models
- Analysis should clearly identify which jobs convert directly and which need alternatives

---

## Analysis Structure (MANDATORY)

**All analyses MUST follow this exact format.** Each section must be a separate paragraph with the section header followed by a colon. This format is required for validation and consistency.

```
Classification: [Category]. [Detailed explanation WHY based on specific evidence from the DSX files — stage types found, connectors and the systems they reach, activities, etc. Must be specific to THIS entry.]

Sources & Destinations: [List the actual sources and targets found in the DSX: connector tables, files, data sets. State the system type. Identify if INTERNAL or EXTERNAL.]

Purpose: [Business purpose — what does this entry accomplish, what business domain does it serve, who depends on it.]

Conversion: [Assessment of conversion readiness — which parallel jobs become dbt models directly, what needs alternatives, specific risks from custom code, exec commands, routines or SQL overrides.]
```

**Format Requirements:**
1. Each section header must start at the beginning of a paragraph: `Classification:`, `Sources & Destinations:`, `Purpose:`, `Conversion:`
2. Sections must be separated by blank lines (paragraph breaks)
3. Total analysis should be 150-300 words

---

## Writing Guidelines

### Identify Source Types

- A connector whose connection or schema is the platform being migrated → **INTERNAL**
- `PxSequentialFile`, file sets, XML stages reading files → **EXTERNAL** (file-based ingestion)
- `PxDataSet` → **INTERNAL** staging between jobs; dbt replaces it with a model or a table
- A connector to a database that is not being migrated → **EXTERNAL**
- Parameter set values often name the connection: read them before deciding

### Look for Custom Code Indicators

These increase complexity:
- `JavaStagePX`, `PxBuildOp`, `PxCustom` — manual rewrite needed
- `CJSExecCmdActivity` — shell commands to replace
- `CJSRoutineActivity` calling BASIC routines — logic to rewrite
- User SQL or `SelectStatement` overrides in connector `XMLProperties` with complex SQL
- Transformer derivations calling routines or using stage variables for state

### Recognize Transformation Patterns

- Transformer with business formulas → Data Transformation
- Several lookups → dimensional enrichment
- Aggregator + Sort → reporting/analytics pipeline
- Change Capture / Change Apply / Surrogate Key → SCD or incremental load patterns
- Filter / Switch → conditional data distribution

### Call Out External Connections

If you find external sources, explicitly state them:
- "`PxSequentialFile` reads `/data/in/orders.csv` — **EXTERNAL** file-based ingestion"
- "`OracleConnectorPX` reads a source system schema that is not migrated — **requires alternative ingestion solution**"

### Recognize Hidden Ingestion

An entry may look like transformation but actually ingest:
- Exec commands that download, unzip or move files before the jobs run
- Java or XML stages calling services
- Connectors whose parameter set points at another system

---

## Quality Checklist

Before submitting analysis, verify:

- [ ] Classification includes clear reasoning explaining WHY (not just the label)
- [ ] Sources explicitly state the system type and whether INTERNAL or EXTERNAL
- [ ] Custom code (Java, BuildOp, routines, exec commands) is called out specifically
- [ ] SQL overrides are mentioned if present
- [ ] Conversion section identifies which jobs convert and which need alternatives
- [ ] Analysis is 150-300 words

---

## Update JSON Command

After completing analysis, run from the project root:

```bash
scai assessment etl update --platform datastage '<JOB_PATH>' \
  --ai-status DONE \
  --ai-analysis "..." \
  --classification "Ingestion|Data Transformation|Configuration & Control|Mixed: Ingestion + Transformation"
```

`<JOB_PATH>` is the `Relative Path` that `scai assessment etl pending --platform datastage` printed.
If the command refuses the analysis (`ASM0019`), rewrite it to the format above and run it again.
For any other non-zero exit, stop. Do not write a substitute HTML file.
