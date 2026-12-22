namespace AiFirst.Producer.Tests;

using System;
using System.Linq;
using AiFirst.Producer;
using Snowflake.SnowConvert.EtlToDbt.DbtGeneration;
using Snowflake.SnowConvert.EtlToDbt.Models;

/// <summary>
/// Writers of one table in an ODI mapping: the engine puts them all in the first writer's mart and
/// gives the others no model. A writer whose KM merges, updates or deletes gets a model of its own.
/// </summary>
internal static class FlowWriterTests
{
  public static void AnUpdateWriterOfTheMergeWritersTableIsAFlowWriter()
  {
    var ir = AiFirstProducerIrHydrator.Hydrate(Ir(Writer("merge", "DIM_B", "PRJ.IKM Oracle Merge"), Writer("upd", "DIM_B", "PRJ.IKM Oracle Update")), "odi");
    Check(ir.FlowWritersByNodeId is { Count: 1 } flow && flow["upd"] == "merge", "the update writer follows the merge writer");
    Check(Must.Exist(ir.SinkWritesByNodeId)["upd"].Mode == "update_only", $"update sink is {ir.SinkWritesByNodeId["upd"].Mode}");
    Check(ir.SinkWritesByNodeId["merge"].Mode == AiFirstProducerIrHydrator.AppendSinkMode, "the first writer's sink is untouched");
  }

  public static void AppendWritersAndUnstatedKmsStayInOneModel()
  {
    var ir = AiFirstProducerIrHydrator.Hydrate(
      Ir(Writer("a", "T", "PRJ.IKM Oracle Control Append"), Writer("b", "T", "IKM SQL Insert"), Writer("c", "T", null)), "odi");
    Check(ir.FlowWritersByNodeId is null, "append and unstated writers keep the engine's combination");
  }

  public static void AnAppendWriterAfterAMergeWriterKeepsLoadingTheTable()
  {
    foreach (var (keyed, mode) in new[] { ("PRJ.IKM Oracle Merge", "merge"), ("PRJ.IKM Oracle Update", "update_only"), ("PRJ.IKM SQL Delete", "delete") })
    {
      foreach (var later in new[] { "PRJ.IKM Oracle Control Append", "PRJ.IKM Oracle Insert", null })
      {
        var ir = AiFirstProducerIrHydrator.Hydrate(Ir(Writer("k", "T", keyed), Writer("a", "T", later)), "odi");
        Check(ir.FlowWritersByNodeId is { Count: 1 } flow && flow["k"] == "a", $"{keyed} then {later ?? "unstated"}: the earlier keyed writer follows the appending writer");
        Check(Must.Exist(ir.SinkWritesByNodeId)["a"].Mode == AiFirstProducerIrHydrator.AppendSinkMode, "the appending writer stays in the engine's combination, so its rows are still inserted");
        Check(ir.SinkWritesByNodeId["k"].Mode == mode, $"{keyed}: sink is {ir.SinkWritesByNodeId["k"].Mode}");
      }
    }
  }

  public static void AnUpdateWriterAheadOfAnInsertWriterIsAFlowWriterAndAMergeOfAnotherTableIsNot()
  {
    // M_DIM_A: ST_DIM_A_UPDATE (update) then ST_DIM_A_INSERT (insert) load ST_DIM_A; DIM_A merges alone.
    var ir = AiFirstProducerIrHydrator.Hydrate(
      Ir(Writer("cd", "DIM_A", "PRJ.IKM Oracle Merge"), Writer("upd", "ST_DIM_A", "PRJ.IKM Oracle Update"), Writer("ins", "ST_DIM_A", "PRJ.IKM Oracle Insert")),
      "odi");
    Check(ir.FlowWritersByNodeId is { Count: 1 } flow && flow["upd"] == "ins", "the update writer follows the insert writer");
    Check(Must.Exist(ir.SinkWritesByNodeId)["upd"].Mode == "update_only", $"update sink is {ir.SinkWritesByNodeId["upd"].Mode}");
    Check(ir.SinkWritesByNodeId["ins"].Mode == AiFirstProducerIrHydrator.AppendSinkMode, "the insert writer appends");
  }

  public static void AKeyedWriterAfterAnAppendWriterIsAFlowWriterWithItsOwnMode()
  {
    var ir = AiFirstProducerIrHydrator.Hydrate(Ir(Writer("a", "T", "PRJ.IKM Oracle Control Append"), Writer("d", "T", "PRJ.IKM SQL Delete")), "odi");
    Check(ir.FlowWritersByNodeId is { Count: 1 } flow && flow["d"] == "a", "the delete writer follows the append writer");
    Check(Must.Exist(ir.SinkWritesByNodeId)["d"].Mode == "delete", $"delete sink is {ir.SinkWritesByNodeId["d"].Mode}");
  }

  public static void WritersOfDifferentTablesOrSchemasAreNotFlowWriters()
  {
    var different = AiFirstProducerIrHydrator.Hydrate(
      Ir(Writer("m", "T1", "PRJ.IKM Oracle Merge"), Writer("u", "T2", "PRJ.IKM Oracle Update")), "odi");
    Check(different.FlowWritersByNodeId is null, "different tables");
    var schemas = AiFirstProducerIrHydrator.Hydrate(
      Ir(Writer("m", "T", "PRJ.IKM Oracle Merge", "S1"), Writer("u", "T", "PRJ.IKM Oracle Update", "S2")), "odi");
    Check(schemas.FlowWritersByNodeId is null, "the same table name in two schemas is two tables");
  }

  public static void OtherPlatformsAreUnchanged()
  {
    foreach (var platform in new[] { "hop", "pentaho", "ssis", null })
    {
      var ir = AiFirstProducerIrHydrator.Hydrate(
        Ir(Writer("m", "T", "PRJ.IKM Oracle Merge"), Writer("u", "T", "PRJ.IKM Oracle Update")), platform);
      Check(ir.FlowWritersByNodeId is null, $"{platform}: no flow writers");
      Check(Must.Exist(ir.SinkWritesByNodeId)["u"].Mode == AiFirstProducerIrHydrator.AppendSinkMode, $"{platform}: sink mode");
    }
  }

  public static void TheFlowMartIsOrderedAfterTheFirstWriterAndSaysWhatItDoesNot()
  {
    var ir = AiFirstProducerIrHydrator.Hydrate(Ir(Writer("m", "DIM_B", "PRJ.IKM Oracle Merge"), Writer("u", "DIM_B", "PRJ.IKM Oracle Update")), "odi");
    var target = (TargetTransformation)ir.Pipeline.Nodes.Single(n => n.Id == "u").Element;
    var mart = ProducerFlowWriters.Apply(Mart(target), "dim_b", "m_model");
    var preamble = mart.JinjaConfigPreamble ?? string.Empty;
    Check(preamble.Contains("-- depends_on: {{ ref('m_model') }}", StringComparison.Ordinal), $"depends_on missing: {preamble}");
    Check(preamble.Contains("is not generated", StringComparison.Ordinal), "the model must say the write is not generated");
  }

  private static string Writer(string id, string table, string? ikm, string? schema = null) => $$"""
    { "id": "{{id}}", "type": "Mart", "modelName": "{{id}}_model",
      "element": { "$kind": "TargetTransformation", "Name": "{{id}}", "TableName": "{{table}}",
        {{(schema is null ? "" : $"\"SchemaName\": \"{schema}\",")}}
        {{(ikm is null ? "" : $"\"IkmName\": \"{ikm}\",")}}
        "OutputColumns": [{ "Name": "A", "DataType": "VARCHAR" }] } }
    """;

  private static string Ir(params string[] writers) => $$"""
    {
      "ikm_write_strategies": {
        "append": ["IKM Oracle Control Append", "IKM SQL Control Append", "IKM SQL Insert", "IKM Oracle Insert"],
        "merge": ["IKM Oracle Incremental Update", "IKM SQL Incremental Update", "IKM Oracle Merge"],
        "update": ["IKM Oracle Update"],
        "delete": ["IKM SQL Delete"]
      },
      "nodes": [{{string.Join(",", writers)}}],
      "edges": []
    }
    """;

  private static MartQueryForDbt Mart(Transformation target) => new(
    SqlQueryAst: null!,
    TransformationName: "u",
    Transformation: target,
    Metadata: new DbtArtifactMetadata(
      Tags: [], Materialization: null, PreHook: null, PostHook: null, IncrementalStrategy: null, UniqueKey: null,
      MergeUpdateColumns: null, TargetSchema: null, AliasVar: null, SchemaVar: null, DatabaseVar: null,
      TargetDatabase: null, TargetSchemaIsAbsolute: false, TargetColumnNames: null, UpdateStrategyReplay: null,
      MergeUpdateLegs: null, MergeUpdateLegInsertsUnmatched: false),
    Alias: "u_model");

  private static void Check(bool condition, string message)
  {
    if (!condition)
    {
      throw new InvalidOperationException("FlowWriterTests: " + message);
    }
  }
}
