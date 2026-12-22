namespace AiFirst.Producer.Tests;

using System;
using System.Collections.Generic;
using System.Linq;
using AiFirst.Producer;
using Snowflake.SnowConvert.EtlToDbt.Dbt;
using Snowflake.SnowConvert.EtlToDbt.DbtGeneration;
using Snowflake.SnowConvert.EtlToDbt.Models;

/// <summary>
/// A target's unconditional truncate: ODI keeps its append mart and truncates in a pre_hook, every
/// other platform keeps the engine's <c>table</c> rebuild, and truncate-only-when-rows is unchanged.
/// </summary>
internal static class TruncateWriteModeTests
{
  private const string NodeId = "trg";

  public static void OdiTruncateIsAnIncrementalAppendWithATruncatePreHook()
  {
    var ir = AiFirstProducerIrHydrator.Hydrate(Ir(onlyWhenHaveRows: false), "odi");
    var target = (TargetTransformation)ir.Pipeline.Nodes.Single(n => n.Id == NodeId).Element;
    Check(!target.TruncateTarget, "ODI truncate must not set the engine's TruncateTarget (a table rebuild)");

    var mode = ir.WriteModesByNodeId[NodeId];
    Check(mode.Kind == AiFirstProducerIrHydrator.TargetWriteKind.TruncateThenAppend, $"ODI write mode is {mode.Kind}");
    Check(Must.Exist(ir.SinkWritesByNodeId)[NodeId].Mode == AiFirstProducerIrHydrator.ReplaceSinkMode, "ODI sink must still state replace");

    var macros = new List<DbtMacro>();
    var mart = (MartQueryForDbt)ProducerWriteModes.Apply(Mart(target), mode, macros);
    Check(mart.Metadata.Materialization == DbtModelMaterialization.Incremental, $"materialized {mart.Metadata.Materialization}");
    Check(mart.Metadata.PreHook == "truncate table if exists {{ this }}", $"pre_hook {mart.Metadata.PreHook}");
    Check(mart.Metadata.IncrementalStrategy is null, $"strategy {mart.Metadata.IncrementalStrategy}: the body must stay an append");
    Check(macros.Count == 0, "the pre_hook needs no strategy macro");
  }

  public static void OtherPlatformsTruncateKeepsTheTableRebuild()
  {
    foreach (var platform in new[] { "hop", "hpl", "pentaho", "ktr", null })
    {
      var ir = AiFirstProducerIrHydrator.Hydrate(Ir(onlyWhenHaveRows: false), platform);
      var target = (TargetTransformation)ir.Pipeline.Nodes.Single(n => n.Id == NodeId).Element;
      Check(target.TruncateTarget, $"{platform}: truncate must set TruncateTarget (engine table rebuild)");
      Check(!ir.WriteModesByNodeId.ContainsKey(NodeId), $"{platform}: no producer write mode expected");
      Check(Must.Exist(ir.SinkWritesByNodeId)[NodeId].Mode == AiFirstProducerIrHydrator.ReplaceSinkMode, $"{platform}: sink mode");
    }
  }

  public static void TruncateOnlyWhenHaveRowsIsUnchanged()
  {
    foreach (var platform in new[] { "odi", "hop", "pentaho" })
    {
      var ir = AiFirstProducerIrHydrator.Hydrate(Ir(onlyWhenHaveRows: true), platform);
      var target = (TargetTransformation)ir.Pipeline.Nodes.Single(n => n.Id == NodeId).Element;
      Check(!target.TruncateTarget, $"{platform}: replace_if_rows must not set TruncateTarget");
      var mode = ir.WriteModesByNodeId[NodeId];
      Check(mode.Kind == AiFirstProducerIrHydrator.TargetWriteKind.ReplaceIfRows, $"{platform}: write mode is {mode.Kind}");
      Check(Must.Exist(ir.SinkWritesByNodeId)[NodeId].Mode == "replace_if_rows", $"{platform}: sink mode");
    }
  }

  private static string Ir(bool onlyWhenHaveRows) => $$"""
    {
      "nodes": [
        {
          "id": "{{NodeId}}", "type": "Mart", "modelName": "trg",
          "element": {
            "$kind": "TargetTransformation", "Name": "TRG", "TableName": "CALENDARS_A",
            "TruncateTarget": "true", "OnlyWhenHaveRows": "{{(onlyWhenHaveRows ? "Y" : "N")}}",
            "OutputColumns": [{ "Name": "A", "DataType": "VARCHAR" }]
          }
        }
      ],
      "edges": []
    }
    """;

  private static MartQueryForDbt Mart(Transformation target) => new(
    SqlQueryAst: null!,
    TransformationName: NodeId,
    Transformation: target,
    Metadata: new DbtArtifactMetadata(
      Tags: [], Materialization: null, PreHook: null, PostHook: null, IncrementalStrategy: null, UniqueKey: null,
      MergeUpdateColumns: null, TargetSchema: null, AliasVar: null, SchemaVar: null, DatabaseVar: null,
      TargetDatabase: null, TargetSchemaIsAbsolute: false, TargetColumnNames: null, UpdateStrategyReplay: null,
      MergeUpdateLegs: null, MergeUpdateLegInsertsUnmatched: false),
    Alias: "calendars_a");

  private static void Check(bool condition, string message)
  {
    if (!condition)
    {
      throw new InvalidOperationException("TruncateWriteModeTests: " + message);
    }
  }
}
