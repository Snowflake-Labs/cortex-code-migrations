// <copyright file="AiFirstProducerIrHydrator.cs" company="Snowflake Inc">
//        Copyright (c) 2019-2026 Snowflake Inc. All rights reserved.
// </copyright>

namespace AiFirst.Producer;

using System;
using System.Collections.Generic;
using System.Linq;
using System.Text.Json;
using Mobilize.Snow.Issues;
using Snowflake.SnowConvert.EtlToDbt.Dag;
using Snowflake.SnowConvert.EtlToDbt.Models;
using Snowflake.SnowConvert.EtlToDbt.Models.Columns;
using Snowflake.SnowConvert.EtlToDbt.Models.Enums;

/// <summary>
/// Deterministic JSON → engine-IR hydrator for the AI-first producer. This is the piece that makes
/// the producer DATA-driven: an agent emits the JSON, this class turns it into the exact same
/// <see cref="DagPipeline{T}"/> of <see cref="Transformation"/> objects a hand-written test body
/// would build, and the production dbt emitter renders it. No parser, no source file.
/// </summary>
/// <remarks>
/// <para>
/// The schema deliberately does NOT expose <c>ColumnExpression.IsLocal</c>, <c>IsLagged</c>,
/// <c>SetVariableKind</c> or <c>Transformation.IsReusable</c>. Those are the Informatica-specific
/// fields invariants 5 and 6 forbid a producer from setting, and the cheapest way to enforce a
/// "must not set" rule is a schema that cannot express it. <c>TableColumnReference</c> is withheld
/// for the same reason: setting it injects aliases into the <c>source_data</c> CTE.
/// </para>
/// <para>
/// Every lookup is strict. A missing required property, an unknown <c>$kind</c>, a duplicate node id
/// or an edge naming a node that is not in <c>nodes</c> all throw. A producer schema that silently
/// tolerates a typo would push the failure into the generated SQL, where it looks like a conversion
/// bug rather than a malformed input.
/// </para>
/// <para>
/// <c>"$kind": null</c> is the one thing that is NOT a typo, and it is handled separately. The
/// identification framework emits a node with an explicit null <c>$kind</c> plus
/// <c>_unsupported: "&lt;native kind&gt;"</c> for an element it identified but could not map to a
/// data-flow element — on SSIS that is the Data Flow Task CONTAINER, which in the engine becomes a
/// DIRECTORY plus a row in the orchestration SQL, never a dbt model. That is a faithful report, not a
/// malformed input, so it hydrates into <see cref="HydratedIr.UnsupportedNodes"/> instead of throwing.
/// A <c>$kind</c> that is a STRING the dispatch does not know still throws: an unrecognised name is a
/// producer mistake, whereas an explicit null is a producer statement.
/// </para>
/// <para>
/// A null <c>$kind</c> keeps the node out of the graph and therefore drops every edge touching it,
/// which on the DataStage export cost 19 of 19 edges. So a producer that identified a genuine
/// DATA-FLOW element it cannot translate must not use null — it says
/// <c>"$kind": "UnsupportedTransformation"</c> instead, keeping <c>_unsupported</c> alongside. The
/// node stays in the graph with its edges, the engine's own
/// <see cref="UnsupportedTransformation"/> translator emits a NULL-projecting placeholder with a
/// NOT-SUPPORTED EWI, and the framework's census still reports <c>NotSupported</c> because its
/// <c>element.$kind</c> obligation is still unmet. Null is now reserved for what it always meant
/// structurally: a container or an orchestration element that no data-flow class describes.
/// </para>
/// </remarks>
internal static partial class AiFirstProducerIrHydrator
{
  /// <summary>
  /// The hydrated graph plus the per-node dbt model names. The model name is carried per node rather
  /// than derived, because the seam supplies no platform-neutral naming policy — see
  /// <c>findings/12-dataflow-producer.md</c>.
  /// </summary>
  /// <param name="Pipeline">The data-flow graph, containing only nodes a translator handles.</param>
  /// <param name="ModelNamesByNodeId">dbt model name per data-flow node id.</param>
  /// <param name="UnsupportedNodes">
  /// Nodes the producer declared with <c>"$kind": null</c>. Surfaced rather than dropped: on SSIS this
  /// is exactly the control-flow container the ORCHESTRATION half of the producer has to emit a task
  /// for, so discarding it would throw away the one fact the other half needs.
  /// </param>
  /// <param name="EdgesDroppedForUnsupportedNodes">
  /// Edges removed because an endpoint was unsupported, as <c>"from -&gt; to"</c>. Recorded rather than
  /// skipped silently, because a lost edge changes which model a downstream <c>ref()</c> points at.
  /// </param>
  /// <param name="SourceRelationsByNodeId">
  /// The physical relation a <c>SourceQualifier</c> node reads, per node id, when the producer stated
  /// one as <c>element.TableName</c>. Carried OUT-OF-BAND rather than set on the hydrated element,
  /// because <see cref="SourceQualifier"/> has no <c>TableName</c> property: the engine takes the
  /// relation from the <see cref="Source"/> entities <c>ctx.GetIncomingEntities</c> returns, which is
  /// a CONTEXT question and is answered in
  /// <see cref="AiFirstProducerDataFlowContext.GetIncomingEntities"/>. See there for why this is not
  /// an extra graph node.
  /// </param>
  /// <param name="Parameters">
  /// The unit's run-time values: the IR's optional top-level <c>parameters</c> block (named
  /// parameters), then its <c>variables</c> block (names a project or environment file sets).
  /// Empty when the document references none.
  /// </param>
  /// <param name="WriteModesByNodeId">
  /// The write mode of each target whose mart the producer adjusts after the engine translates it.
  /// Absent for a target the engine's output already writes correctly.
  /// </param>
  /// <param name="ParameterFile">
  /// The IR's optional <c>parameter_file</c> name: the environment file a run swaps through
  /// CONFIG <c>param_file</c>. Null when there is none.
  /// </param>
  /// <param name="SinkWritesByNodeId">
  /// How each target writes its table and which table columns identify a row of it, for every
  /// target, whether or not the producer adjusts its mart. Null when the caller built none.
  /// </param>
  /// <param name="TableColumnReadsByNodeId">
  /// The SourceQualifier nodes whose stated table is the whole read, so the producer may read their
  /// columns from it: only when the IR carries <c>source_reads_table_columns</c>, and never for an
  /// element that also states query text. Null when the caller built none.
  /// </param>
  /// <param name="KnownIdenticalFunctions">
  /// The IR's optional <c>known_functions_identical</c>: the source functions that mean the same on
  /// Snowflake. Empty when the IR names none.
  /// </param>
  /// <param name="ConcatNullAsEmpty">
  /// The IR's optional <c>concat_null_as_empty</c>: the source's <c>||</c> reads NULL as the empty
  /// string (Oracle), so a target expression's concatenation is rewritten to keep that.
  /// </param>
  /// <param name="SequencesByNodeId">
  /// The sequences the emitter listed for a node (<c>element.SequencesUsed</c>): the only ones whose
  /// qualified <c>NEXTVAL</c> a target expression of that node may name. Null when the caller built none.
  /// </param>
  /// <param name="EngineTableKeysByNodeId">
  /// ODI only: the table name the engine is handed for a target it must not UNION ALL into the mart of
  /// the first writer of its bare table name. The engine decides "this table already has a mart" on the
  /// bare name alone, so such a writer is translated under a distinct name. Two cases: a target whose
  /// bare table name another target shares under a different database or schema (its mart's alias is
  /// put back to the real table), and a flow writer (<see cref="FlowWritersByNodeId"/>; its mart's
  /// alias is its own model name). Null when no target needs it.
  /// </param>
  /// <param name="UnmappedTargetColumnsAreNull">
  /// The IR's optional <c>unmapped_target_columns_are_null</c>: a target column no input feeds is
  /// legitimately unmapped, so the mart selects it as a typed NULL.
  /// </param>
  /// <param name="FlowWritersByNodeId">
  /// ODI only: each writer of a table that merges, updates or deletes where another writer loads the
  /// same table, mapped to the first writer of that table that appends (the first writer when none
  /// does). The engine puts such a writer into the first writer's mart and gives it no model of its own, so the producer translates it as a target
  /// of its own on a relation of its own. Null when no table has one.
  /// </param>
  /// <param name="CrossMappingReads">
  /// ODI only: each source datastore that reads a table another mapping of the unit writes, with the
  /// writers it must run after (see <c>AiFirstProducerIrHydrator.CrossMappingReads.cs</c>). Null when
  /// there is none.
  /// </param>
  internal sealed record HydratedIr(
    DagPipeline<Transformation> Pipeline,
    IReadOnlyDictionary<string, string> ModelNamesByNodeId,
    IReadOnlyList<UnsupportedIrNode> UnsupportedNodes,
    IReadOnlyList<string> EdgesDroppedForUnsupportedNodes,
    IReadOnlyDictionary<string, string> SourceRelationsByNodeId,
    IReadOnlyDictionary<string, IReadOnlyList<ModelAuthoredFact>> ModelAuthoredByNodeId,
    IReadOnlyList<IrParameter> Parameters,
    IReadOnlyDictionary<string, TargetWriteMode> WriteModesByNodeId,
    string? ParameterFile = null,
    IReadOnlyDictionary<string, SinkWrite>? SinkWritesByNodeId = null,
    IReadOnlySet<string>? TableColumnReadsByNodeId = null,
    IReadOnlySet<string>? KnownIdenticalFunctions = null,
    bool ConcatNullAsEmpty = false,
    IReadOnlyDictionary<string, IReadOnlySet<string>>? SequencesByNodeId = null,
    IReadOnlyDictionary<string, string>? EngineTableKeysByNodeId = null,
    bool UnmappedTargetColumnsAreNull = false,
    IReadOnlyDictionary<string, string>? FlowWritersByNodeId = null,
    IReadOnlyList<CrossMappingRead>? CrossMappingReads = null);

  /// <summary>How a target writes its table, where the engine's translation is not the whole answer.</summary>
  internal enum TargetWriteKind
  {
    /// <summary>MERGE on the key: update <see cref="TargetWriteMode.UpdateColumns"/>, insert the rest.</summary>
    Upsert,

    /// <summary>MERGE on the key: insert keys not in the table, never update.</summary>
    InsertOnly,

    /// <summary>Replace the table's rows, but only when this run's input has rows.</summary>
    ReplaceIfRows,

    /// <summary>
    /// Empty the pre-created table, then append this run's rows (an ODI IKM's TRUNCATE or DELETE_ALL).
    /// </summary>
    TruncateThenAppend,

    /// <summary>Per row, a flag field picks INSERT, UPDATE on the key, or DELETE on the key.</summary>
    Synchronize,

    /// <summary>A versioned (slowly changing, type 2) dimension keyed by a generated technical key.</summary>
    Scd2,

    /// <summary>UPDATE on the key: overwrite <see cref="TargetWriteMode.UpdateColumns"/> of matching rows, insert nothing.</summary>
    UpdateOnly,

    /// <summary>DELETE the rows whose key matches; insert nothing.</summary>
    DeleteOnly,

    /// <summary>Insert each combination of the key columns not in the table, with a generated technical key.</summary>
    Combination,

    /// <summary>Change no row: the writer can load none (an ODI target whose required attributes are not insertable).</summary>
    NoWrite,
  }

  /// <summary>One target's write mode.</summary>
  /// <param name="Kind">The write semantics.</param>
  /// <param name="KeyColumns">The table columns the write matches on; empty for ReplaceIfRows.</param>
  /// <param name="UpdateColumns">The table columns an Upsert or a Synchronize overwrites; empty otherwise.</param>
  /// <param name="Spec">
  /// The settings a producer strategy macro reads from the model's config (Synchronize, Scd2,
  /// Combination); null for the kinds the engine's own strategies cover.
  /// </param>
  /// <param name="OneRowPerKey">
  /// True when the source applies its rows one at a time, so the model keeps one input row per key.
  /// False for a set-based MERGE (an ODI IKM's): every input row reaches the MERGE, and the rows of a
  /// key the table does not hold are all inserted.
  /// </param>
  internal sealed record TargetWriteMode(
    TargetWriteKind Kind,
    IReadOnlyList<string> KeyColumns,
    IReadOnlyList<string> UpdateColumns,
    IReadOnlyDictionary<string, object?>? Spec = null,
    bool OneRowPerKey = true);

  /// <summary>One unit parameter or variable as the IR states it.</summary>
  /// <param name="Name">The source name; its ConstantReference is the CONFIG, --vars and var() key.</param>
  /// <param name="Default">The conversion-time value; empty when the document states none.</param>
  /// <param name="DataType">The Snowflake type recorded in CONFIG.</param>
  /// <param name="IsParameter">True for a named parameter, false for a variable.</param>
  /// <param name="Section">The CONFIG section: <c>package</c> or <c>project</c>.</param>
  internal sealed record IrParameter(
    string Name, string Default, string DataType, bool IsParameter = true, string Section = "package");

  /// <summary>
  /// One fact a MODEL authored rather than the document stating it — TIER 2 of the fallback ladder.
  /// </summary>
  /// <remarks>
  /// <para>
  /// WHY THIS CROSSES THE BOUNDARY AT ALL. Tier 2 is engine-rendered output built from a
  /// model-supplied payload: the producer's IR carries the payload as ordinary values, so by the time
  /// the engine's translators see them they are indistinguishable from values a rule read out of the
  /// document. MEASURED consequence on <c>poc/blind-run/runU/pentaho</c>:
  /// <c>int_derive_fullname_and_birthyear.sql</c> shipped
  /// <c>FirstName || ' ' || MiddleName || ' ' || LastName AS FullName</c> and
  /// <c>YEAR(BirthDate) AS BirthYear</c> with NO marker of any kind, while the .ktr states both as
  /// Java. Tier 3 has always been stamped <c>SSC-AI-AUTHORED</c>; tier 2 was invisible, so stage 4's
  /// MODEL-AUTHORED count read 2 on a tree where 3 of 4 models hold model-authored content.
  /// </para>
  /// <para>
  /// The producer already draws this line: <c>MODEL</c> is its own provenance class in the slot
  /// ledger, for exactly this reason. It was kept there and dropped from the artifact, which is the
  /// only thing a reviewer reads.
  /// </para>
  /// </remarks>
  /// <param name="Path">The IR field the model supplied, e.g. <c>element.OutputColumns[0]</c>.</param>
  /// <param name="Sidecar">The sidecar key it came from, e.g. <c>sidecar:OutputColumns</c>.</param>
  /// <param name="Detail">The producer's own account of what was supplied and why.</param>
  internal sealed record ModelAuthoredFact(string Path, string Sidecar, string Detail);

  /// <summary>
  /// A node the producer identified and explicitly declared unmappable to a data-flow element.
  /// </summary>
  /// <param name="Id">The node id, which on SSIS is the element's refId and therefore its FullName.</param>
  /// <param name="Name">The element's display name.</param>
  /// <param name="NativeKind">The source platform's own type name, from <c>_unsupported</c>.</param>
  /// <param name="ModelName">
  /// The sanitized identifier the producer computed for this node, when it stated one. Null when it
  /// did not. Used by the ORCHESTRATION half for the dbt project directory and the Snowflake task
  /// name — never as a model name, because this node produces no model.
  /// </param>
  internal sealed record UnsupportedIrNode(string Id, string Name, string NativeKind, string? ModelName = null);

  internal static HydratedIr Hydrate(string json, string? platformId = null, ProducerTargetKeys? targetKeys = null)
  {
    using var document = JsonDocument.Parse(json);
    var root = document.RootElement;
    var superseded = DialectPlatform.IsOdi(platformId) ? SupersededTruncatingWriters(root) : new Dictionary<string, string>();

    var flowWriters = DialectPlatform.IsOdi(platformId) ? FlowWritersOf(root, superseded) : null;
    var ikmStrategies = IkmStrategies(root);
    var crossMappingReads = DialectPlatform.IsOdi(platformId) ? CrossMappingReadsOf(root, superseded) : null;

    var nodes = new List<DagNode<Transformation>>();
    var nodesById = new Dictionary<string, DagNode<Transformation>>(StringComparer.Ordinal);
    var modelNames = new Dictionary<string, string>(StringComparer.Ordinal);
    var sourceRelations = new Dictionary<string, string>(StringComparer.Ordinal);
    var odiSourceIdentities = DialectPlatform.IsOdi(platformId)
      ? new Dictionary<string, (string Schema, string Database)>(StringComparer.Ordinal)
      : null;
    var readsTableColumns = root.TryGetProperty("source_reads_table_columns", out var readsJson)
      && readsJson.ValueKind == JsonValueKind.True;
    var tableColumnReads = new HashSet<string>(StringComparer.Ordinal);
    var knownIdentical = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
    if (root.TryGetProperty("known_functions_identical", out var knownJson) && knownJson.ValueKind == JsonValueKind.Array)
    {
      knownIdentical.UnionWith(knownJson.EnumerateArray().Select(f => f.GetString() ?? string.Empty));
    }
    var concatNullAsEmpty = root.TryGetProperty("concat_null_as_empty", out var concatJson)
      && concatJson.ValueKind == JsonValueKind.True;
    var unmappedAreNull = root.TryGetProperty("unmapped_target_columns_are_null", out var unmappedJson)
      && unmappedJson.ValueKind == JsonValueKind.True;
    var unsupported = new List<UnsupportedIrNode>();
    var modelAuthored =
      new Dictionary<string, IReadOnlyList<ModelAuthoredFact>>(StringComparer.Ordinal);
    var unsupportedIds = new HashSet<string>(StringComparer.Ordinal);
    var writeModes = new Dictionary<string, TargetWriteMode>(StringComparer.Ordinal);
    var sinkWrites = new Dictionary<string, SinkWrite>(StringComparer.Ordinal);
    var sequences = new Dictionary<string, IReadOnlySet<string>>(StringComparer.Ordinal);

    foreach (var nodeJson in Required(root, "nodes").EnumerateArray())
    {
      var id = RequiredString(nodeJson, "id");
      var elementJson = Required(nodeJson, "element");
      if (OptionalStringList(elementJson, "SequencesUsed") is { Count: > 0 } sequencesUsed)
      {
        sequences.Add(id, new HashSet<string>(sequencesUsed, StringComparer.OrdinalIgnoreCase));
      }

      // An explicit null $kind is the producer saying "I identified this element and it has no
      // data-flow mapping". Take it at its word: record it and keep it out of the graph, because a
      // container is not a model.
      //
      // `modelName` IS read here now, and the comment that used to say it "is meaningless for
      // something that never becomes a model" was the reason a wrong task graph shipped. The
      // container's modelName is the only sanitized, injectivity-checked identifier the producer
      // computes for it, and the ORCHESTRATION half needs exactly that: a directory name and a
      // Snowflake task name for the unit of work. It stays OPTIONAL, because a producer is not
      // obliged to name something it declared unmappable.
      if (Required(elementJson, "$kind").ValueKind == JsonValueKind.Null)
      {
        unsupported.Add(new UnsupportedIrNode(
          id,
          RequiredString(elementJson, "Name"),
          elementJson.TryGetProperty("_unsupported", out var nativeKind)
            ? nativeKind.GetString() ?? string.Empty
            : string.Empty,
          nodeJson.TryGetProperty("modelName", out var containerModelName)
            ? containerModelName.GetString()
            : null));

        if (!unsupportedIds.Add(id))
        {
          throw new InvalidOperationException($"Duplicate node id in producer IR: '{id}'.");
        }

        continue;
      }

      // "type" selects Staging vs Intermediate, i.e. whether the downstream ref() is prefixed
      // stg_raw__ or int_. Load-bearing: a wrong value still renders, still parses, and points at a
      // model that does not exist.
      var type = RequiredString(nodeJson, "type");
      var modelName = RequiredString(nodeJson, "modelName");

      var filledRefusal = DatabaseFilledRefusal(elementJson, platformId, flowWriters?.ContainsKey(id) == true,
        StrategyOf(ikmStrategies, OptionalString(elementJson, "IkmName")), targetKeys);
      var node = new DagNode<Transformation>(id, type, HydrateElement(elementJson, id, platformId, superseded, unmappedAreNull, filledRefusal));
      nodes.Add(node);
      if (!nodesById.TryAdd(id, node) || unsupportedIds.Contains(id))
      {
        throw new InvalidOperationException($"Duplicate node id in producer IR: '{id}'.");
      }

      modelNames.Add(id, modelName);

      var writeMode = WriteModeOf(node.Element, elementJson, platformId);
      if (writeMode is not null)
      {
        writeModes.Add(id, writeMode);
      }

      if (SinkWriteOf(node.Element, elementJson, writeMode) is { } sinkWrite)
      {
        // A flow writer's rows reach the table through the KM's own write, not through its model.
        if (flowWriters?.ContainsKey(id) == true)
        {
          sinkWrite = sinkWrite with { Mode = FlowSinkMode(StrategyOf(ikmStrategies, OptionalString(elementJson, "IkmName"))) };
        }

        // ODI states its update key by name only; its columns come from the target table's DDL.
        if (DialectPlatform.IsOdi(platformId))
        {
          sinkWrite = WithUpdateKey(sinkWrite, elementJson, StrategyOf(ikmStrategies, OptionalString(elementJson, "IkmName")), targetKeys);
        }

        // An ODI writer whose KM merges, updates or deletes, and whose keys are known, writes on them.
        if (DialectPlatform.IsOdi(platformId) && writeMode is null && flowWriters?.ContainsKey(id) != true
          && OdiKeyedWriteOf(sinkWrite, node.Element, elementJson, StrategyOf(ikmStrategies, OptionalString(elementJson, "IkmName"))) is var (keyed, keyedSink))
        {
          sinkWrite = keyedSink;
          if (keyed is not null)
          {
            writeModes.Add(id, keyed);
          }
        }

        // An ODI appending writer whose required attributes are not insertable loads no row.
        if (DialectPlatform.IsOdi(platformId) && !writeModes.ContainsKey(id) && flowWriters?.ContainsKey(id) != true
          && OdiNoWriteOf(sinkWrite, node.Element, elementJson, StrategyOf(ikmStrategies, OptionalString(elementJson, "IkmName")), targetKeys) is var (noWrite, noWriteSink))
        {
          sinkWrite = noWriteSink;
          if (noWrite is not null)
          {
            writeModes.Add(id, noWrite);
          }
        }

        sinkWrites.Add(id, sinkWrite);
      }

      // TIER-2 PROVENANCE, read for the node it belongs to. OPTIONAL: a document that needed no
      // sidecar has none, and that is the normal case on the two platforms the engine supports.
      if (nodeJson.TryGetProperty("modelAuthored", out var authoredJson)
        && authoredJson.ValueKind == JsonValueKind.Array)
      {
        var facts = new List<ModelAuthoredFact>();
        foreach (var factJson in authoredJson.EnumerateArray())
        {
          facts.Add(new ModelAuthoredFact(
            RequiredString(factJson, "path"),
            RequiredString(factJson, "sidecar"),
            factJson.TryGetProperty("detail", out var d) ? d.GetString() ?? string.Empty : string.Empty));
        }

        if (facts.Count > 0)
        {
          modelAuthored.Add(id, facts);
        }
      }

      // THE SOURCE RELATION, read here and applied by the context. A producer that
      // identified the table a source reads says so as `element.TableName` on a
      // SourceQualifier node. SourceQualifier has no TableName property to hydrate into,
      // and inventing one would be an engine change; the engine asks for the relation a
      // different way -- `GetIncomingEntities(sq)` returning Source entities -- so the
      // value is kept beside the graph and answered there.
      if (node.Element is SourceQualifier
        && OptionalString(elementJson, "TableName") is { Length: > 0 } relation)
      {
        if (odiSourceIdentities is not null)
        {
          var alias = AiFirstProducerDataFlowContext.SanitizeRelationIdentifier(relation);
          var identity = (
            Schema: ProducerTargetKeys.IdentifierIdentity(OptionalString(elementJson, "SchemaName")),
            Database: ProducerTargetKeys.IdentifierIdentity(OptionalString(elementJson, "Database")));
          if (odiSourceIdentities.TryGetValue(alias, out var previous) && previous != identity)
          {
            throw new InvalidOperationException(
              $"Ambiguous ODI source raw.{alias}: schema/database {previous} and {identity} share one dbt source name.");
          }

          odiSourceIdentities[alias] = identity;
        }

        sourceRelations.Add(id, relation);

        // A table that sits beside query text is not the whole read: leave such a source to the engine.
        if (readsTableColumns && !QueryTextKeys.Any(k => OptionalString(elementJson, k) is { Length: > 0 }))
        {
          tableColumnReads.Add(id);
        }
      }
    }

    var edges = new List<DagEdge<Transformation>>();
    var droppedEdges = new List<string>();
    foreach (var edgeJson in Required(root, "edges").EnumerateArray())
    {
      var fromId = RequiredString(edgeJson, "from");
      var toId = RequiredString(edgeJson, "to");
      if (unsupportedIds.Contains(fromId) || unsupportedIds.Contains(toId))
      {
        droppedEdges.Add($"{fromId} -> {toId}");
        continue;
      }

      var from = ResolveNode(nodesById, fromId);
      var to = ResolveNode(nodesById, toId);
      var label = edgeJson.TryGetProperty("label", out var labelJson) ? labelJson.GetString() : null;
      edges.Add(new DagEdge<Transformation>(from, to, label));
    }

    var parameters = new List<IrParameter>();
    foreach (var (block, isParameter) in new[] { ("parameters", true), ("variables", false) })
    {
      if (!root.TryGetProperty(block, out var blockJson) || blockJson.ValueKind != JsonValueKind.Array)
      {
        continue;
      }

      foreach (var parameterJson in blockJson.EnumerateArray())
      {
        parameters.Add(new IrParameter(
          RequiredString(parameterJson, "name"),
          OptionalString(parameterJson, "default") ?? string.Empty,
          OptionalString(parameterJson, "type") is { Length: > 0 } type ? type : "VARCHAR",
          isParameter,
          OptionalString(parameterJson, "section") is { Length: > 0 } section ? section : "package"));
      }
    }

    string? parameterFile = null;
    if (root.TryGetProperty("parameter_file", out var parameterFileJson)
      && parameterFileJson.ValueKind == JsonValueKind.Object)
    {
      parameterFile = OptionalString(parameterFileJson, "name");
    }

    edges = WriteOutputRows.Route(nodes, edges, modelNames, writeModes, DialectPlatform.IsOdi(platformId));
    var pipeline = new DagPipeline<Transformation> { Nodes = nodes, Edges = edges };
    return new HydratedIr(
      pipeline, modelNames, unsupported, droppedEdges, sourceRelations, modelAuthored, parameters, writeModes,
      parameterFile, sinkWrites, tableColumnReads, knownIdentical, concatNullAsEmpty, sequences,
      DialectPlatform.IsOdi(platformId) ? EngineTableKeys(nodes, flowWriters, modelNames) : null,
      unmappedAreNull, flowWriters, crossMappingReads);
  }

  /// <summary>
  /// ODI: of several writers that truncate the same qualified table before loading it, only the last
  /// one's rows survive, so the earlier ones must not be UNION ALLed into the mart. Maps each earlier
  /// writer's node id to the id of the writer that replaces it. Document order stands for run order,
  /// which an export does not state.
  /// </summary>
  private static Dictionary<string, string> SupersededTruncatingWriters(JsonElement root)
  {
    var lastByTarget = new Dictionary<(string, string, string), string>();
    var writers = new List<(string Id, (string, string, string) Target)>();
    foreach (var nodeJson in Required(root, "nodes").EnumerateArray())
    {
      var elementJson = Required(nodeJson, "element");
      if (OptionalString(elementJson, "$kind") != "TargetTransformation"
        || !IsYes(elementJson, "TruncateTarget") || IsYes(elementJson, "OnlyWhenHaveRows"))
      {
        continue;
      }

      var id = RequiredString(nodeJson, "id");
      var target = QualifiedTarget(elementJson);
      writers.Add((id, target));
      lastByTarget[target] = id;
    }

    return writers.Where(w => lastByTarget[w.Target] != w.Id).ToDictionary(w => w.Id, w => lastByTarget[w.Target]);
  }

  /// <summary>The identity two writers share when they name the same table.</summary>
  internal static (string Database, string Schema, string Table) QualifiedTarget(JsonElement elementJson)
    => QualifiedTarget(OptionalString(elementJson, "Database"), OptionalString(elementJson, "SchemaName"), RequiredString(elementJson, "TableName"));

  /// <inheritdoc cref="QualifiedTarget(JsonElement)"/>
  internal static (string Database, string Schema, string Table) QualifiedTarget(string? database, string? schema, string table) => (
    ProducerTargetKeys.IdentifierIdentity(database),
    ProducerTargetKeys.IdentifierIdentity(schema),
    AiFirstProducerDataFlowContext.SanitizeRelationIdentifier(table).ToUpperInvariant());

  /// <summary>
  /// ODI: a distinct engine table name for every target that shares its bare table name with a
  /// target in another database or schema (the first qualification seen keeps the real name), and for
  /// every flow writer. A flow writer's key names its model too, so it is never the key of the
  /// appending writers of its own qualified table, which still combine.
  /// </summary>
  private static IReadOnlyDictionary<string, string>? EngineTableKeys(
    List<DagNode<Transformation>> nodes,
    IReadOnlyDictionary<string, string>? flowWriters,
    IReadOnlyDictionary<string, string> modelNames)
  {
    var keys = new Dictionary<string, string>(StringComparer.Ordinal);
    var targets = nodes.Where(n => n.Element is TargetTransformation).ToList();
    static (string, string, string) Identity(TargetTransformation t) => QualifiedTarget(t.Database, t.SchemaName, t.TableName);
    foreach (var byTable in targets.GroupBy(n => Identity((TargetTransformation)n.Element).Item3, StringComparer.Ordinal))
    {
      var first = Identity((TargetTransformation)byTable.First().Element);
      foreach (var node in byTable)
      {
        var target = (TargetTransformation)node.Element;
        if (Identity(target) != first)
        {
          keys.Add(node.Id, $"{target.TableName}.{target.Database}.{target.SchemaName}".ToLowerInvariant());
        }
      }
    }

    foreach (var node in targets.Where(n => flowWriters?.ContainsKey(n.Id) == true))
    {
      var target = (TargetTransformation)node.Element;
      keys[node.Id] = $"{target.TableName}.{target.Database}.{target.SchemaName}.{modelNames[node.Id]}".ToLowerInvariant();
    }

    return keys.Count == 0 ? null : keys;
  }

  // Element keys that state a query, filter or join beside the table (the engine's SourceQualifier modes).
  private static readonly string[] QueryTextKeys = ["SqlQuery", "SourceFilter", "UserDefinedJoin", "Query"];

  private static TargetWriteMode? WriteModeOf(Transformation element, JsonElement elementJson, string? platformId)
  {
    if (element is not UnsupportedTransformation && StatefulWriteModeOf(elementJson) is { } stateful)
    {
      return stateful;
    }

    switch (element)
    {
      case OptimizedUpdateStrategyTargetTransformation:
        var keys = RequiredStringList(elementJson, "KeyColumns");
        var updates = OptionalStringList(elementJson, "UpdateColumns")
          .Where(c => !keys.Contains(c, StringComparer.OrdinalIgnoreCase))
          .ToList();
        return IsYes(elementJson, "UpdateBypassed") || updates.Count == 0
          ? new TargetWriteMode(TargetWriteKind.InsertOnly, keys, [])
          : new TargetWriteMode(TargetWriteKind.Upsert, keys, updates);
      case TargetTransformation when IsYes(elementJson, "TruncateTarget") && IsYes(elementJson, "OnlyWhenHaveRows"):
        return new TargetWriteMode(TargetWriteKind.ReplaceIfRows, [], []);
      case TargetTransformation when IsYes(elementJson, "TruncateTarget") && DialectPlatform.IsOdi(platformId):
        return new TargetWriteMode(TargetWriteKind.TruncateThenAppend, [], []);
      default:
        return null;
    }
  }

  /// <summary>
  /// The engine class a keyed write becomes, or a degraded placeholder when the document states a
  /// key the class cannot match on.
  /// </summary>
  /// <remarks>
  /// <para>
  /// Insert/update becomes <see cref="OptimizedUpdateStrategyTargetTransformation"/> with a constant
  /// INSERT-or-UPDATE expression, the move the engine itself makes for an Informatica session's
  /// "Treat source rows as" override: incremental merge, unique_key = the key columns (marked
  /// <c>IsPrimaryKey</c> below), alias = the table. Update and Delete become
  /// <see cref="OleDbCommandTransformation"/> with no SQL, which the engine translates from its key
  /// and update columns alone into update_only / delete_only.
  /// </para>
  /// <para>
  /// A key whose condition is not <c>=</c>, or an Insert/update key the transform never writes, has
  /// no MERGE equivalent (the ON clause would match on a subset of the keys, or on a column the
  /// model does not project), so the element degrades instead of being written on the wrong key.
  /// </para>
  /// </remarks>
  private static Transformation HydrateKeyedWrite(string kind, JsonElement elementJson)
  {
    var tableName = AiFirstProducerDataFlowContext.SanitizeRelationIdentifier(RequiredString(elementJson, "TableName"));
    var keys = RequiredStringList(elementJson, "KeyColumns");
    var written = HydrateColumns(elementJson, "OutputColumns").Select(c => c.Name).ToList();

    var refusal = OptionalStringList(elementJson, "KeyConditions").Any(c => c.Trim() != "=")
      ? "a key condition other than '=' has no MERGE equivalent"
      : keys.FirstOrDefault(k => !written.Contains(k, StringComparer.OrdinalIgnoreCase)) is { } unwritten
        ? $"key column '{unwritten}' is not a column this transform writes"
        : null;
    if (kind == "UpdateTargetTransformation"
      && !written.Any(c => !keys.Contains(c, StringComparer.OrdinalIgnoreCase)))
    {
      refusal ??= "an update with no column to set";
    }

    if (refusal is not null)
    {
      return new UnsupportedTransformation
      {
        OriginalTransformationText = (OptionalString(elementJson, "_unsupported") ?? kind) + "\n" + refusal,
        IssueCodeForNotConverted = IssueName.ExceptionThrownWhileConverting,
      };
    }

    return kind switch
    {
      "UpsertTargetTransformation" => new OptimizedUpdateStrategyTargetTransformation
      {
        TableName = tableName,
        InlinedUpdateStrategyExpression = "IIF(FALSE, DD_INSERT, DD_UPDATE)",
      },
      "UpdateTargetTransformation" => new OleDbCommandTransformation
      {
        TableName = tableName,
        CommandType = OleDbCommandType.Update,
        UniqueKeyColumns = keys.ToList(),
        UpdateColumns = written
          .Where(c => !keys.Contains(c, StringComparer.OrdinalIgnoreCase))
          .Distinct(StringComparer.OrdinalIgnoreCase)
          .ToList(),
      },
      _ => new OleDbCommandTransformation
      {
        TableName = tableName,
        CommandType = OleDbCommandType.Delete,
        UniqueKeyColumns = keys.ToList(),
      },
    };
  }

  private static Transformation HydrateElement(
    JsonElement elementJson, string nodeId, string? platformId, IReadOnlyDictionary<string, string> superseded,
    bool unmappedTargetColumnsAreNull = false, string? targetRefusal = null)
  {
    // Never null here: Hydrate routes an explicit null $kind to UnsupportedNodes before this point.
    var kind = RequiredString(elementJson, "$kind");
    Transformation element = kind switch
    {
      // A read whose query is bound to the rows of an upstream transform (Hop Table input with
      // <lookup> or execute_each_row=Y) is a per-row lookup. The engine takes a SourceQualifier's
      // graph predecessor for the relation it reads, so it would print source('raw', <upstream>).
      "SourceQualifier" => RowBoundReadRefusal(elementJson) is { } rowBound
        ? new UnsupportedTransformation
        {
          OriginalTransformationText = (OptionalString(elementJson, "_unsupported") ?? kind) + "\n" + rowBound,
          IssueCodeForNotConverted = IssueName.ExceptionThrownWhileConverting,
        }
        : new SourceQualifier(),
      "ExpressionTransformation" => new ExpressionTransformation(),

      // WIDENING (blind run follow-up). The vocabulary above was TWO element kinds, which is why
      // DataStage and Pentaho emitted zero models: every real pipeline has a target and most have a
      // filter, and neither had a door. Both classes below are platform-NEUTRAL and both already have
      // registered translators, so this is a switch arm, not new translation logic.
      //
      // PAYLOAD IS REQUIRED, NOT OPTIONAL, and that is a safety rule rather than strictness.
      // FilterTranslator's shared base falls back to `WHERE TRUE` when FilterConditions is empty and
      // records it only as a LOG WARNING. A filter that silently becomes TRUE does not fail, it
      // returns every row -- an unfiltered dataset that looks like a successful migration. That is
      // strictly worse than not representing the filter at all, because the honest alternative
      // (UnsupportedTransformation) carries a blocking EWI into the artifact where a reviewer sees it.
      //
      // So a producer that cannot extract the predicate must NOT claim FilterTransformation. Throwing
      // here would be wrong too -- it would lose the whole document over one element -- so the
      // PRODUCER decides: emit.py only assigns these kinds when the required payload resolved, and
      // otherwise falls through to degrade_to. This throw exists to catch a producer that ignores
      // that contract, which is a bug in the producer exactly as an unknown $kind string is.
      "FilterTransformation" => new FilterTransformation
      {
        FilterConditions = RequiredString(elementJson, "FilterConditions"),
      },

      // TableName is likewise required: TargetTranslator uses it to name the relation being written,
      // AND (TargetHelper.GetAliasForTargetModelName -> DbtModel.Alias) interpolates it verbatim into
      // `config(alias='...')` -- an unquoted-context string, same defect shape as the Source-side
      // UNC-path-as-identifier problem, so it gets the same sanitization here.
      // Schema and Database are genuinely optional -- plenty of source documents state neither, and
      // absent is a truthful answer for them, unlike an absent filter predicate.
      //
      // TruncateTarget is the engine's slot for "this write replaces the table", so the translator
      // forces `table`. Truncate only when the input has rows has no engine slot: own strategy.
      // ODI keeps the engine's append mart: a `table` rebuild would drop the table ODI's target DDL
      // pre-created, so the truncate becomes a pre_hook instead (TargetWriteKind.TruncateThenAppend).
      "TargetTransformation" when superseded.TryGetValue(nodeId, out var replacedBy) => new UnsupportedTransformation
      {
        OriginalTransformationText = (OptionalString(elementJson, "_unsupported") ?? kind) + "\n"
          + $"this ODI target truncates its table before loading it, and the writer '{replacedBy}' of the same table loads after it, "
          + "so only that writer's rows remain; it is not combined with this one",
        IssueCodeForNotConverted = IssueName.ExceptionThrownWhileConverting,
      },
      "TargetTransformation" when targetRefusal is not null => new UnsupportedTransformation
      {
        OriginalTransformationText = (OptionalString(elementJson, "_unsupported") ?? kind) + "\n" + targetRefusal,
        IssueCodeForNotConverted = IssueName.ExceptionThrownWhileConverting,
      },
      "TargetTransformation" => new TargetTransformation
      {
        TableName = AiFirstProducerDataFlowContext.SanitizeRelationIdentifier(RequiredString(elementJson, "TableName")),
        SchemaName = OptionalString(elementJson, "SchemaName"),
        Database = OptionalString(elementJson, "Database"),
        TruncateTarget = IsYes(elementJson, "TruncateTarget") && !IsYes(elementJson, "OnlyWhenHaveRows")
          && !DialectPlatform.IsOdi(platformId),
      },

      // KEYED WRITES INTO A NAMED TABLE (Hop Insert/update, Update, Delete). Each hands the engine a
      // class it already translates into a mart aliased to the table, so no new translation logic
      // lives here. See HydrateKeyedWrite for the class each one becomes.
      "UpsertTargetTransformation" or "UpdateTargetTransformation" or "DeleteTargetTransformation"
        => HydrateKeyedWrite(kind, elementJson),

      // Writes the engine has no strategy for (Synchronize after merge, Dimension and Combination
      // lookup/update): the engine's update-strategy target builds the mart and a producer strategy
      // macro does the write; see AiFirstProducerIrHydrator.StatefulSinks.cs.
      "SynchronizeTargetTransformation" or "DimensionTargetTransformation" or "CombinationTargetTransformation"
        => HydrateStatefulWrite(kind, elementJson),
      "MergeRowsDiffTransformation" => HydrateMergeRowsDiff(elementJson),

      // NOT WIDENED, and it is worth recording why rather than leaving it looking like an oversight.
      // RouterTransformation is `public abstract` and its only concrete subclasses are
      // SsisRouterTransformation and InfPcRouterTransformation; RouterTranslator<T> is abstract too.
      // So there is no neutral router to instantiate -- a producer would have to pick a platform's
      // subclass and thereby assert that platform. That is the same defect shape as ENG-017/ENG-018
      // (a closed vocabulary forcing a producer to name a platform it is not), one level up: not a
      // wrong issue NAME but a wrong element CLASS. Filed rather than worked around.
      //
      // Consequence, stated plainly: a multi-output router (SSIS Conditional Split with two live
      // branches, an Informatica Router) still cannot be represented. Our blind scenario uses a
      // single-branch filter, so it is reachable via FilterTransformation -- but that is a property
      // of the scenario, not a general capability.

      // The HONEST-DEGRADATION door. A producer that identified an element and has no honest
      // data-flow class for it has two ways to say so, and they are NOT the same statement:
      //
      //   "$kind": null                       -> "this is not a data-flow element at all"
      //   "$kind": "UnsupportedTransformation" -> "this IS a data-flow element and I cannot
      //                                            translate it"
      //
      // The second one has to stay IN the graph, because dropping it drops every edge touching
      // it — measured at 19 of 19 edges on the DataStage export, i.e. 43 nodes and no lineage
      // whatsoever. UnsupportedTransformation is the engine's own class for this case: its
      // translator projects `null AS <col>` per output column and attaches a NOT-SUPPORTED EWI,
      // so downstream refs still resolve and the output says plainly that it is a placeholder.
      //
      // OriginalTransformationText is filled from `_unsupported`, the producer's own name for the
      // native element type, so the emitted comment names WHAT could not be translated rather
      // than only that something could not be — plus `_unsupported_body`, the element's own
      // SOURCE FRAGMENT, when the producer supplied one. See UnsupportedSourceText.
      // IssueCodeForNotConverted defaults (per UnsupportedTransformation's own declaration) to
      // IssueName.InformaticaPcTransformationNotSupported -- SSC-EWI-INF0001, unconditionally, on
      // every platform, because the engine has exactly one native caller of this class and it is
      // Informatica. On the three platforms that reach this producer without an
      // Informatica-native document (Alteryx/Pentaho/DataStage), that Informatica-coded EWI was
      // getting written straight into the placeholder's blocking comment. Native only when the
      // document genuinely is Informatica; every other platform gets the same General-dialect
      // fallback IssueForExceptionOnPipelineElement uses (see AiFirstProducerDataFlowContext).
      "UnsupportedTransformation" => new UnsupportedTransformation
      {
        OriginalTransformationText = UnsupportedSourceText(elementJson),
        IssueCodeForNotConverted = DialectPlatform.IsInformaticaNative(platformId)
          ? IssueName.InformaticaPcTransformationNotSupported
          : IssueName.ExceptionThrownWhileConverting,
      },

      _ => throw new NotSupportedException(
        $"Producer IR node '{nodeId}' declares element $kind '{kind}', which no registered translator handles. "
        + "An unmatched type falls through TransformationUnitTranslator's dispatch and produces NOTHING."),
    };

    element.Name = RequiredString(elementJson, "Name");
    element.Id = nodeId;
    element.InputColumns = HydrateColumns(elementJson, "InputColumns");
    element.OutputColumns = HydrateColumns(elementJson, "OutputColumns");

    // Columns of the target table the mapping does not state, read from its DDL (target_table_columns.py).
    // They join the stated ones only when the table opts in; the unmapped-column rule then selects each
    // as a typed NULL, since no input feeds it. One the mapping states is not added twice.
    if (unmappedTargetColumnsAreNull && element is TargetTransformation)
    {
      var stated = element.OutputColumns.Select(c => c.Name).ToHashSet(StringComparer.OrdinalIgnoreCase);
      var unstated = HydrateColumns(elementJson, "UnstatedTableColumns").Where(c => stated.Add(c.Name)).ToList();
      element.OutputColumns.AddRange(unstated);
      ProducerUnmappedTargetColumns.MarkUnstated(element, unstated.Select(c => c.Name));
    }

    // INVARIANT 3 RESOLVED BY MEASUREMENT. The rule was to leave `Columns` empty "until a spike
    // proves otherwise", and leaving it empty WAS that spike. It has now produced its result, so the
    // clause is discharged rather than still open.
    //
    // What proved it: with TargetTransformation newly reachable, every mart model on all four blind
    // platforms emitted a column-less outer projection --
    //
    //     WITH source_data AS (SELECT FullName, BirthYear FROM ...)
    //     SELECT              <-- nothing here
    //     FROM source_data AS sd
    //
    // -- while the CTE above it was correct. TargetTranslatorBase iterates `target.Columns` for the
    // outer projection (not OutputColumns, which feeds the CTE), so an empty Columns yields valid-
    // looking SQL that selects nothing. Unrunnable, and NOT flagged by the artifact inspector, whose
    // column test reads between SELECT and FROM on the FIRST such pair it finds -- the CTE's.
    //
    // Populated from OutputColumns rather than InputColumns because Columns is the element's own
    // projection, which is what it emits, and for a target OutputColumns is itself derived from the
    // inbound columns by the producer. Same list, so no new claim is introduced here: this line
    // changes which engine property can SEE the columns, not what the columns are.
    element.Columns = element.OutputColumns;

    // A target column written from a differently named stream field. Hydrated onto
    // TableColumnReference for targets only: the engine's target projection resolves the upstream
    // column through it, and on every other kind it would inject aliases into the source_data CTE.
    if (element is TargetTransformation
      && elementJson.TryGetProperty("OutputColumns", out var targetColumnsJson))
    {
      var i = 0;
      foreach (var columnJson in targetColumnsJson.EnumerateArray())
      {
        if (OptionalString(columnJson, "SourceColumn") is { Length: > 0 } sourceColumn)
        {
          element.OutputColumns[i].TableColumnReference = sourceColumn;
        }

        i++;
      }
    }

    // The engine reads the key from InputColumns[].IsPrimaryKey. InputColumns[i] is the stream
    // field written into OutputColumns[i], so the flag follows the table column's name.
    if (element is OptimizedUpdateStrategyTargetTransformation)
    {
      var keys = RequiredStringList(elementJson, "KeyColumns");
      for (var i = 0; i < element.OutputColumns.Count; i++)
      {
        var isKey = keys.Contains(element.OutputColumns[i].Name, StringComparer.OrdinalIgnoreCase);
        element.OutputColumns[i].IsPrimaryKey = isKey;
        if (i < element.InputColumns.Count)
        {
          element.InputColumns[i].IsPrimaryKey = isKey;
        }
      }
    }

    if (element is OptimizedUpdateStrategyTargetTransformation)
    {
      AddStreamOnlyColumns(element, elementJson);
    }

    if (element is HopMergeRowsDiffTransformation mergeRows)
    {
      element.OutputColumns.Add(new Column { Name = mergeRows.FlagField });
    }

    // The OLE DB Command translator looks each key and update column up in InputColumns BY TABLE
    // COLUMN NAME and reads the stream field from its TableColumnReference.
    if (element is OleDbCommandTransformation
      && elementJson.TryGetProperty("OutputColumns", out var writtenJson))
    {
      var inputs = new List<Column>();
      foreach (var columnJson in writtenJson.EnumerateArray())
      {
        var name = RequiredString(columnJson, "Name");
        if (inputs.Any(c => string.Equals(c.Name, name, StringComparison.OrdinalIgnoreCase)))
        {
          continue;
        }

        inputs.Add(new Column
        {
          Name = name,
          TableColumnReference = OptionalString(columnJson, "SourceColumn") is { Length: > 0 } stream ? stream : null,
        });
      }

      element.InputColumns = inputs;
      element.OutputColumns = inputs.Select(c => new Column { Name = c.Name }).ToList();
      element.Columns = element.OutputColumns;
    }

    return element;
  }

  private static bool IsYes(JsonElement owner, string propertyName)
    => OptionalString(owner, propertyName) is { } value
      && value.Trim().ToUpperInvariant() is "Y" or "YES" or "TRUE" or "1";

  private static string? RowBoundReadRefusal(JsonElement elementJson)
  {
    var rowsFrom = OptionalString(elementJson, "RowsFromTransform")?.Trim();
    if (!string.IsNullOrEmpty(rowsFrom))
    {
      return $"a query bound to the rows of '{rowsFrom}' (a per-row lookup) has no translation; "
        + $"'{rowsFrom}' supplies its parameters, not the relation it reads";
    }

    return IsYes(elementJson, "ExecuteEachRow")
      ? "a query run once per incoming row (execute_each_row=Y) has no translation"
      : null;
  }

  private static IReadOnlyList<string> RequiredStringList(JsonElement owner, string propertyName)
  {
    var values = OptionalStringList(owner, propertyName);
    return values.Count > 0
      ? values
      : throw new InvalidOperationException($"Producer IR property '{propertyName}' must be a non-empty string list.");
  }

  private static IReadOnlyList<string> OptionalStringList(JsonElement owner, string propertyName)
  {
    if (!owner.TryGetProperty(propertyName, out var value) || value.ValueKind == JsonValueKind.Null)
    {
      return [];
    }

    return value.ValueKind == JsonValueKind.Array
      ? value.EnumerateArray().Select(v => v.GetString() ?? string.Empty).Where(v => v.Length > 0).ToList()
      : throw new InvalidOperationException($"Producer IR property '{propertyName}' must be a string list.");
  }

  /// <summary>
  /// The text a degraded node carries into its placeholder model as line comments: the native kind
  /// name, then the element's own source fragment when the producer supplied one.
  /// </summary>
  /// <remarks>
  /// <para>
  /// WHAT CHANGED AND WHAT DELIBERATELY DID NOT. This used to be <c>_unsupported</c> alone — the
  /// native kind NAME — so every degraded element in every platform rendered as a single line,
  /// <c>--CTransformerStage</c>. That names what failed and says nothing about what was lost.
  /// Vanilla SnowConvert's own not-supported path emits the original element commented out
  /// (<c>UnsupportedTransformationConfigurator.GetCommentText</c> serialises the transformation plus
  /// its connectors), and a placeholder that quotes the source is useful to both readers of the
  /// file: a human recovering the logic by hand, and a tier-3 model asked to replace the very model
  /// it is reading.
  /// </para>
  /// <para>
  /// <c>_unsupported</c> KEEPS ITS MEANING. The kind name is emitted FIRST and unchanged, so the
  /// existing marker line is byte-identical and the <c>$kind: null</c> path — which reads the same
  /// property for <see cref="UnsupportedIrNode.NativeKind"/> — is untouched. The body is an addition
  /// beside it, never a redefinition of it: losing the kind name would break the one thing the old
  /// placeholder got right.
  /// </para>
  /// <para>
  /// NO ESCAPING HAPPENS HERE. The producer emits a body that is already safe for a SQL comment —
  /// newlines normalised (the engine's
  /// <c>UnsupportedTransformationComments.WithSourceText</c> splits on them and emits one line
  /// comment each), Jinja delimiters spaced apart because dbt renders templates before any SQL
  /// parser sees the file, and the length capped by the platform table with the cut announced
  /// inside the body. Duplicating that here would put the same policy in two places and let them
  /// disagree.
  /// </para>
  /// </remarks>
  private static string UnsupportedSourceText(JsonElement elementJson)
  {
    var kind = OptionalString(elementJson, "_unsupported") ?? string.Empty;
    var body = OptionalString(elementJson, "_unsupported_body");
    return string.IsNullOrEmpty(body) ? kind : kind + "\n" + body;
  }

  private static List<Column> HydrateColumns(JsonElement ownerJson, string propertyName)
  {
    var columns = new List<Column>();
    if (!ownerJson.TryGetProperty(propertyName, out var arrayJson))
    {
      return columns;
    }

    foreach (var columnJson in arrayJson.EnumerateArray())
    {
      var kind = columnJson.TryGetProperty("$kind", out var kindJson) ? kindJson.GetString() : null;
      Column column = kind switch
      {
        null or "Column" => new Column(),
        "ColumnExpression" => new ColumnExpression { Expression = RequiredString(columnJson, "Expression") },
        _ => throw new NotSupportedException($"Producer IR declares column $kind '{kind}', which is not supported."),
      };

      column.Name = RequiredString(columnJson, "Name");
      if (columnJson.TryGetProperty("DataType", out var dataType))
      {
        column.DataType = dataType.GetString() ?? string.Empty;
      }

      if (columnJson.TryGetProperty("Precision", out var precision))
      {
        column.Precision = precision.GetInt32();
      }

      if (columnJson.TryGetProperty("Scale", out var scale))
      {
        column.Scale = scale.GetInt32();
      }

      if (columnJson.TryGetProperty("TableColumnReference", out var tableColumnReference))
      {
        column.TableColumnReference = tableColumnReference.GetString();
      }

      columns.Add(column);
    }

    return columns;
  }

  private static DagNode<Transformation> ResolveNode(
    IReadOnlyDictionary<string, DagNode<Transformation>> nodesById, string id)
    => nodesById.TryGetValue(id, out var node)
      ? node
      : throw new InvalidOperationException(
        $"Producer IR edge references node '{id}', which is not declared in 'nodes'. Invariant 4 requires "
        + "edges to reference nodes that are also in the graph.");

  private static JsonElement Required(JsonElement owner, string propertyName)
    => owner.TryGetProperty(propertyName, out var value)
      ? value
      : throw new InvalidOperationException($"Producer IR is missing required property '{propertyName}'.");

  private static string RequiredString(JsonElement owner, string propertyName)
    => Required(owner, propertyName).GetString()
      ?? throw new InvalidOperationException($"Producer IR property '{propertyName}' must be a string.");

  /// <summary>
  /// Reads an optional string property, returning <c>null</c> when it is absent OR explicitly null.
  /// </summary>
  /// <remarks>
  /// Absent and JSON-null are deliberately collapsed here, which is the opposite of the rule that
  /// governs <c>$kind</c>. For <c>$kind</c> the distinction is load-bearing — absent means "no door
  /// onto this element", explicit null means "not a data-flow element at all" — so collapsing them
  /// there would erase a real statement. For a target's schema or database it is not: both spellings
  /// mean the source document does not say, and inventing a difference between them would invent a
  /// distinction the producer never drew.
  /// </remarks>
  private static string? OptionalString(JsonElement owner, string propertyName)
    => owner.TryGetProperty(propertyName, out var value) && value.ValueKind != JsonValueKind.Null
      ? value.GetString()
      : null;
}
