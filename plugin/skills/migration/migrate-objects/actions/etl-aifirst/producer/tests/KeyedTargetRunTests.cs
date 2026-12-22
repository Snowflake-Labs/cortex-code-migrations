namespace AiFirst.Producer.Tests;

using System;
using System.IO;
using System.Linq;
using System.Text.Json.Nodes;
using AiFirst.Producer;

/// <summary>
/// <c>Program.Run</c> on ODI targets that share a table name across schemas: the engine translates
/// each under a synthetic key, and the written mart must carry the real table and schema, with no
/// trace of the key in what the engine reports.
/// </summary>
internal static class KeyedTargetRunTests
{
  public static void KeyedTargetsWriteTheirRealTableAndNameItInIssues()
  {
    var work = Path.Combine(AppContext.BaseDirectory, "keyed-target-run");
    if (Directory.Exists(work))
    {
      Directory.Delete(work, recursive: true);
    }

    Directory.CreateDirectory(work);
    var irPath = Path.Combine(work, "ir.json");
    File.WriteAllText(irPath, Ir());
    Program.Run(irPath, Path.Combine(work, "out"), noShim: false, sourceDocument: "x.odi", declaredPlatform: "odi");

    var marts = Directory.GetFiles(Path.Combine(work, "out"), "*.sql", SearchOption.AllDirectories)
      .Where(f => Must.Exist(Path.GetDirectoryName(f)).EndsWith("marts", StringComparison.Ordinal))
      .ToDictionary(f => Path.GetFileNameWithoutExtension(f), File.ReadAllText);
    Check(marts.Keys.OrderBy(k => k).SequenceEqual(["a", "b", "c"]), $"one mart per writer, got {string.Join(",", marts.Keys)}");
    foreach (var (id, schema) in new[] { ("a", "S1"), ("b", "S2"), ("c", "S3") })
    {
      Check(marts[id].Contains($"schema='{schema}'", StringComparison.Ordinal), $"{id}: schema {schema}");
      Check(marts[id].Contains("alias='t'", StringComparison.Ordinal), $"{id}: alias is the real table");
    }

    // The writer with no projection raises the engine's missing-fields issue with the target name as
    // its argument; that must be the table, not the key the engine was handed.
    Check(!marts["b"].Contains("t..s2", StringComparison.Ordinal), "the issue names the engine key");
    Check(marts["b"].Contains("'S2.t'", StringComparison.Ordinal), "the issue names the qualified table");

    // Read after the loop, so these show the real name was put back.
    var references = File.ReadAllText(Path.Combine(work, "out", "Reports", "ObjectReferences.NA.csv"));
    foreach (var table in new[] { "S1.t", "S2.t", "S3.t" })
    {
      Check(references.Contains($",{table},{table},", StringComparison.Ordinal), $"the report references {table}");
    }

    Check(!references.Contains("t..s", StringComparison.Ordinal), "the key leaked into the report");
  }

  private static string Ir()
  {
    JsonObject Column() => new() { ["Name"] = "A", ["DataType"] = "VARCHAR" };
    JsonObject Target(string id, string schema, bool projected) => new()
    {
      ["id"] = id, ["type"] = "Mart", ["modelName"] = id,
      ["element"] = new JsonObject
      {
        ["$kind"] = "TargetTransformation", ["Name"] = id, ["TableName"] = "T", ["SchemaName"] = schema,
        ["TruncateTarget"] = "false", ["OnlyWhenHaveRows"] = "false",
        ["InputColumns"] = new JsonArray(Column()),
        ["OutputColumns"] = projected ? new JsonArray(Column()) : new JsonArray(),
      },
    };

    var ir = new JsonObject
    {
      ["nodes"] = new JsonArray(
        new JsonObject
        {
          ["id"] = "ext", ["type"] = "Source", ["modelName"] = "ext",
          ["element"] = new JsonObject
          {
            ["$kind"] = "SourceQualifier", ["Name"] = "EXT", ["TableName"] = "EXT",
            ["OutputColumns"] = new JsonArray(Column()),
          },
        },
        Target("a", "S1", true), Target("b", "S2", false), Target("c", "S3", true)),
      ["edges"] = new JsonArray(
        new JsonObject { ["from"] = "ext", ["to"] = "a" },
        new JsonObject { ["from"] = "ext", ["to"] = "b" },
        new JsonObject { ["from"] = "ext", ["to"] = "c" }),
    };
    return ir.ToJsonString();
  }

  private static void Check(bool condition, string message)
  {
    if (!condition)
    {
      throw new InvalidOperationException("KeyedTargetRunTests: " + message);
    }
  }
}
