namespace AiFirst.Producer.Tests;

using System;
using System.Linq;
using System.Text;
using AiFirst.Producer;
using Snowflake.SnowConvert.EtlToDbt.Models;

/// <summary>
/// Which writers of a table are combined into one mart. The engine UNION ALLs writers of one bare
/// table name; for ODI, writers in different schemas are separate targets, and writers that each
/// truncate the same table before loading it leave only the last one's rows.
/// </summary>
internal static class TargetGroupingTests
{
  public static void OdiTargetsInDifferentSchemasAreNotCombined()
  {
    var ir = AiFirstProducerIrHydrator.Hydrate(
      Ir(Target("a", "T", schema: "S1"), Target("b", "T", schema: "S2"), Target("c", "T", schema: "S3")), "odi");

    var keys = ir.EngineTableKeysByNodeId;
    Check(keys is not null && !keys.ContainsKey("a"), "the first qualification keeps the real table name");
    Check(Must.Exist(keys).ContainsKey("b") && keys.ContainsKey("c") && keys["b"] != keys["c"], "each other schema needs its own engine key");
    Check(keys["b"] != "t" && keys["c"] != "t", "an engine key must differ from the bare table");
    Check(ir.Pipeline.Nodes.All(n => ((TargetTransformation)n.Element).TableName == "t"), "the hydrated table stays the real one");
    Check(Must.Exist(ir.SinkWritesByNodeId).Values.All(w => w.Table == "t"), "sink writes state the real table");
  }

  public static void OdiTargetsOfDifferentTablesAndOfOneSchemaAreLeftAlone()
  {
    var different = AiFirstProducerIrHydrator.Hydrate(Ir(Target("a", "T1"), Target("b", "T2")), "odi");
    Check(different.EngineTableKeysByNodeId is null, "different tables need no engine keys");

    var same = AiFirstProducerIrHydrator.Hydrate(
      Ir(Target("a", "T", schema: "S1", truncate: false), Target("b", "T", schema: "s1", truncate: false)), "odi");
    Check(same.EngineTableKeysByNodeId is null, "one schema (any case) is one target, so appending writers still combine");
    Check(same.Pipeline.Nodes.All(n => n.Element is TargetTransformation), "appending writers are kept");
  }

  public static void OdiTruncatingWritersOfOneTableKeepOnlyTheLast()
  {
    var ir = AiFirstProducerIrHydrator.Hydrate(
      Ir(Target("a", "T", schema: "S1"), Target("b", "T", schema: "S1"), Target("c", "T", schema: "S1")), "odi");

    Check(ir.Pipeline.Nodes.Single(n => n.Id == "a").Element is UnsupportedTransformation, "the first writer is superseded");
    Check(ir.Pipeline.Nodes.Single(n => n.Id == "b").Element is UnsupportedTransformation, "the second writer is superseded");
    Check(ir.Pipeline.Nodes.Single(n => n.Id == "c").Element is TargetTransformation, "the last writer is the mart");
    Check(ir.EngineTableKeysByNodeId is null, "the survivor is alone, so it needs no engine key");
    Check(Must.Exist(ir.SinkWritesByNodeId).Keys.SequenceEqual(["c"]), "only the surviving writer states a sink write");
  }

  public static void OtherPlatformsKeepEveryWriterAndTheEnginesCombination()
  {
    foreach (var platform in new[] { "hop", "hpl", "pentaho", "ktr", "xml", null })
    {
      var ir = AiFirstProducerIrHydrator.Hydrate(
        Ir(Target("a", "T", schema: "S1"), Target("b", "T", schema: "S2"), Target("c", "T", schema: "S2")), platform);
      Check(ir.EngineTableKeysByNodeId is null, $"{platform}: no engine keys");
      Check(ir.Pipeline.Nodes.All(n => n.Element is TargetTransformation), $"{platform}: every writer stays a target");
    }
  }

  private static string Target(string id, string table, string? schema = null, bool truncate = true)
  {
    var schemaJson = schema is null ? string.Empty : $", \"SchemaName\": \"{schema}\"";
    return $$"""
      {
        "id": "{{id}}", "type": "Mart", "modelName": "{{id}}",
        "element": {
          "$kind": "TargetTransformation", "Name": "{{id}}", "TableName": "{{table}}"{{schemaJson}},
          "TruncateTarget": "{{(truncate ? "true" : "false")}}", "OnlyWhenHaveRows": "false",
          "OutputColumns": [{ "Name": "A", "DataType": "VARCHAR" }]
        }
      }
      """;
  }

  private static string Ir(params string[] targets)
  {
    var text = new StringBuilder("{ \"nodes\": [").AppendJoin(",", targets).Append("], \"edges\": [] }");
    return text.ToString();
  }

  private static void Check(bool condition, string message)
  {
    if (!condition)
    {
      throw new InvalidOperationException("TargetGroupingTests: " + message);
    }
  }
}
