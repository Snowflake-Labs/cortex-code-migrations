# Platform Profile: IBM DataStage

## Identity
- platform_id: datastage
- platform_name: "IBM DataStage"
- source_file_extension: .dsx
- source_file_label: "DataStage DSX export"
- source_file_format: "DSX record blocks (text, not XML)"

## Source of Truth
- source_description: >
    The DSX export holds one or more jobs. A sequence job (root record
    `JobType "2"`) defines the activities, their links and trigger conditions,
    and the job parameters it passes down. A parallel job (`JobType "3"`)
    defines stages, links, column metadata and expressions. Parameter sets,
    table definitions and server routines live in separate catalog exports.
- assertion_derivation: >
    Derive test assertions from the DSX stage and link logic (Transformer
    derivations and constraints, join and lookup keys, sort keys, connector
    write modes), NOT from the converted Snowflake SQL. The DSX is the source
    of truth.
- traceability_format: "-- (Trace: DataStage {job}/{stage} → {logic} → {expected})"

## Guides
- orchestration_guide: sequence-job-guide.md
- transformation_guide: parallel-job-guide.md
- element_types: element-types.md
- ewi_directory: ewi/

## Dead Code Stripping
- strip_script: null
- strip_description: null

## Element Classification
- disabled_marker: null
- disabled_reason: "disabled-in-source"
- pipeline_type: null
- external_dep_types:
  - CNotificationActivity
  - CExecCommandActivity

## Source-Specific Vocabulary
- orchestration_term: "sequence job"
- transformation_term: "parallel job"
- unit_term: "DataStage job"
- task_term: "activity"
- container_term: "sequencer"
- variable_binding: "#ParameterSet.parameter#"
- sql_source_attribute: "SelectStatement"
