namespace AiFirst.Producer.Tests;

using System;
using System.IO;
using System.Linq;
using System.Text.Json.Nodes;
using AiFirst.Producer;
using Snowflake.SnowConvert.EtlToDbt.Models;

/// <summary>
/// One mechanism keeps an ODI writer out of the mart the engine builds for the first writer of its
/// bare table name: the writer is translated under an engine table key and its mart's relation is put
/// back afterwards. A target in another database or schema gets the real table back; a flow writer
/// (one that merges, updates or deletes a table another writer loads) gets its own model name.
/// </summary>
internal static class EngineTableKeyTests
{
  public static void AFlowWriterIsTranslatedUnderAKeyOfItsOwn()
  {
    var ir = AiFirstProducerIrHydrator.Hydrate(Ir(Writer("m", "S1", "PRJ.IKM Oracle Merge"), Writer("u", "S1", "PRJ.IKM Oracle Update")), "odi");
    var keys = ir.EngineTableKeysByNodeId;
    Check(keys is { Count: 1 } && keys.ContainsKey("u"), "only the flow writer is keyed");
    Check(Must.Exist(keys)["u"] != "t", "a flow writer's key must differ from the bare table");
    Check(Must.Exist(ir.FlowWritersByNodeId)["u"] == "m", "the flow writer follows the first writer");
  }

  public static void AFlowWriterInAnotherSchemaHasAKeyApartFromItsSchemasWriters()
  {
    var ir = AiFirstProducerIrHydrator.Hydrate(
      Ir(Writer("a", "S1", "PRJ.IKM Oracle Control Append"), Writer("b", "S2", "PRJ.IKM Oracle Merge"), Writer("c", "S2", "PRJ.IKM Oracle Update")), "odi");
    var keys = Must.Exist(ir.EngineTableKeysByNodeId);
    Check(!keys.ContainsKey("a"), "the first qualification keeps the real name");
    Check(keys.ContainsKey("b") && keys.ContainsKey("c") && keys["b"] != keys["c"], "the flow writer is not combined with its schema's first writer");
    Check(Must.Exist(ir.FlowWritersByNodeId)["c"] == "b", "the flow writer follows the first writer of its qualified table, not of the bare name");
  }

  public static void ASupersededWriterIsNeverTheWriterAFlowWriterFollows()
  {
    var ir = AiFirstProducerIrHydrator.Hydrate(
      Ir(
        Writer("w1", "S1", "PRJ.IKM Oracle Control Append", truncate: true),
        Writer("w2", "S1", "PRJ.IKM Oracle Control Append", truncate: true),
        Writer("w3", "S1", "PRJ.IKM Oracle Update")),
      "odi");
    Check(ir.FlowWritersByNodeId is { Count: 1 } flow && flow["w3"] == "w2", "w1 is superseded and has no model, so w3 follows w2");
  }

  public static void QuotedSchemasOfDifferentCaseAreDifferentTargets()
  {
    var ir = AiFirstProducerIrHydrator.Hydrate(
      Ir(
        Writer("w1", "\\\"lower\\\"", "PRJ.IKM Oracle Control Append", truncate: true),
        Writer("w2", "\\\"LOWER\\\"", "PRJ.IKM Oracle Control Append", truncate: true)),
      "odi");
    Check(ir.Pipeline.Nodes.All(n => n.Element is not UnsupportedTransformation), "\"lower\" and \"LOWER\" are two schemas: neither truncating writer is superseded");
  }

  public static void AQuotedUpperCaseSchemaIsTheUnquotedSchema()
  {
    var ir = AiFirstProducerIrHydrator.Hydrate(
      Ir(
        Writer("w1", "\\\"LOWER\\\"", "PRJ.IKM Oracle Control Append", truncate: true),
        Writer("w2", "lower", "PRJ.IKM Oracle Control Append", truncate: true)),
      "odi");
    Check(ir.Pipeline.Nodes.Where(n => n.Element is UnsupportedTransformation).Select(n => n.Id).SequenceEqual(["w1"]), "\"LOWER\" and lower are one target: the earlier truncating writer is superseded");
  }

  public static void RunWritesAFlowMartOnItsOwnRelationAndACrossSchemaMartOnTheTable()
  {
    var work = Path.Combine(AppContext.BaseDirectory, "engine-table-key-run");
    if (Directory.Exists(work))
    {
      Directory.Delete(work, recursive: true);
    }

    Directory.CreateDirectory(work);
    var irPath = Path.Combine(work, "ir.json");
    File.WriteAllText(irPath, RunIr());
    Program.Run(irPath, Path.Combine(work, "out"), noShim: false, sourceDocument: "x.odi", declaredPlatform: "odi");

    var marts = Directory.GetFiles(Path.Combine(work, "out"), "*.sql", SearchOption.AllDirectories)
      .Where(f => Must.Exist(Path.GetDirectoryName(f)).EndsWith("marts", StringComparison.Ordinal))
      .ToDictionary(f => Path.GetFileNameWithoutExtension(f), File.ReadAllText);
    Check(marts.Keys.OrderBy(k => k).SequenceEqual(["m", "u", "x"]), $"one mart per writer, got {string.Join(",", marts.Keys)}");
    Check(marts["m"].Contains("alias='t'", StringComparison.Ordinal) && marts["m"].Contains("schema='S1'", StringComparison.Ordinal), "m: the first writer loads S1.t");
    Check(marts["x"].Contains("alias='t'", StringComparison.Ordinal) && marts["x"].Contains("schema='S2'", StringComparison.Ordinal), "x: the other schema's writer loads S2.t");
    Check(marts["u"].Contains("alias='u'", StringComparison.Ordinal) && marts["u"].Contains("schema='S1'", StringComparison.Ordinal), "u: the flow writer has a relation of its own");
    Check(marts["u"].Contains("-- depends_on: {{ ref('m') }}", StringComparison.Ordinal), "u: the flow writer runs after m");
    Check(marts["u"].Contains("loads S1.t", StringComparison.Ordinal), "u: the note names the qualified table");
    foreach (var (id, text) in marts)
    {
      Check(!text.Contains("t..s", StringComparison.Ordinal), $"{id}: an engine key leaked into the mart");
    }

    var references = File.ReadAllText(Path.Combine(work, "out", "Reports", "ObjectReferences.NA.csv"));
    Check(!references.Contains("t..s", StringComparison.Ordinal), "an engine key leaked into the report");
  }

  private static string Writer(string id, string schema, string ikm, bool truncate = false) => $$"""
    { "id": "{{id}}", "type": "Mart", "modelName": "{{id}}",
      "element": { "$kind": "TargetTransformation", "Name": "{{id}}", "TableName": "T", "SchemaName": "{{schema}}",
        "IkmName": "{{ikm}}", "TruncateTarget": "{{(truncate ? "true" : "false")}}", "OnlyWhenHaveRows": "false",
        "OutputColumns": [{ "Name": "A", "DataType": "VARCHAR" }] } }
    """;

  private static string Ir(params string[] writers) => $$"""
    { {{Strategies}}, "nodes": [{{string.Join(",", writers)}}], "edges": [] }
    """;

  private const string Strategies = """
    "ikm_write_strategies": {
      "append": ["IKM Oracle Control Append"],
      "merge": ["IKM Oracle Merge"],
      "update": ["IKM Oracle Update"]
    }
    """;

  private static string RunIr()
  {
    JsonObject Column() => new() { ["Name"] = "A", ["DataType"] = "VARCHAR" };
    JsonObject Target(string id, string schema, string ikm) => new()
    {
      ["id"] = id, ["type"] = "Mart", ["modelName"] = id,
      ["element"] = new JsonObject
      {
        ["$kind"] = "TargetTransformation", ["Name"] = id, ["TableName"] = "T", ["SchemaName"] = schema,
        ["IkmName"] = ikm, ["TruncateTarget"] = "false", ["OnlyWhenHaveRows"] = "false",
        ["InputColumns"] = new JsonArray(Column()), ["OutputColumns"] = new JsonArray(Column()),
      },
    };

    var ir = Must.Exist(JsonNode.Parse("{" + Strategies + "}")).AsObject();
    ir["nodes"] = new JsonArray(
      new JsonObject
      {
        ["id"] = "ext", ["type"] = "Source", ["modelName"] = "ext",
        ["element"] = new JsonObject
        {
          ["$kind"] = "SourceQualifier", ["Name"] = "EXT", ["TableName"] = "EXT",
          ["OutputColumns"] = new JsonArray(Column()),
        },
      },
      Target("m", "S1", "PRJ.IKM Oracle Merge"), Target("u", "S1", "PRJ.IKM Oracle Update"), Target("x", "S2", "PRJ.IKM Oracle Control Append"));
    ir["edges"] = new JsonArray(
      new JsonObject { ["from"] = "ext", ["to"] = "m" },
      new JsonObject { ["from"] = "ext", ["to"] = "u" },
      new JsonObject { ["from"] = "ext", ["to"] = "x" });
    return ir.ToJsonString();
  }

  private static void Check(bool condition, string message)
  {
    if (!condition)
    {
      throw new InvalidOperationException("EngineTableKeyTests: " + message);
    }
  }
}
