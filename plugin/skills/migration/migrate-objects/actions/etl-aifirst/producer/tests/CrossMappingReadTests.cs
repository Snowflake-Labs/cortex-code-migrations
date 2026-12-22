namespace AiFirst.Producer.Tests;

using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text.Json.Nodes;
using AiFirst.Producer;

/// <summary>
/// In an ODI unit with several mappings, a source datastore that reads a table another
/// mapping writes keeps its <c>source()</c> and is ordered after the writer with a <c>depends_on</c>
/// line. A mapping's reads of its own target, and other platforms, are unchanged.
/// </summary>
internal static class CrossMappingReadTests
{
  public static void AReadOfATableAnotherMappingWritesRunsAfterTheWriter()
  {
    var (models, reads) = Run(Ir(TwoMappings()), "odi");
    var reader = models["stg_raw__b_src"];
    Check(reader.Contains("-- depends_on: {{ ref('a_tgt') }}", StringComparison.Ordinal), $"the reader is ordered after the writer:\n{reader}");
    Check(reader.Contains("{{ source('raw', 't') }}", StringComparison.OrdinalIgnoreCase), $"the read stays a source():\n{reader}");
    Check(!models["stg_raw__a_src"].Contains("depends_on", StringComparison.Ordinal), "the writer's own source is unchanged");
    var read = Must.Exist(Must.Exist(reads).Single());
    Check(Must.Exist(read["reader"]).GetValue<string>() == "B\\SRC" && Must.Exist(read["table"]).GetValue<string>() == "S.T", $"read {read.ToJsonString()}");
    Check(Must.Exist(read["ordered"]).GetValue<bool>() && Must.Exist(read["notes"]).AsArray().Count == 0, $"no note: {read.ToJsonString()}");
  }

  public static void AMappingsReadOfItsOwnTargetIsNotACrossMappingRead()
  {
    // A reads T (LKP) and writes T: its own mapping, as M_DIM_E_INCR_UPD's DIM_E_NOW.
    var nodes = TwoMappings();
    nodes.Add(Source("A\\SELF", "a_self", "T"));
    var ir = AiFirstProducerIrHydrator.Hydrate(Ir(nodes), "odi");
    Check(Must.Exist(ir.CrossMappingReads).Select(r => r.ReaderId).SequenceEqual(["B\\SRC"]), $"reads {string.Join(",", Must.Exist(ir.CrossMappingReads).Select(r => r.ReaderId))}");
  }

  public static void ATableSeveralMappingsWriteIsOrderedAfterEveryWriterAndNoted()
  {
    var nodes = TwoMappings();
    nodes.Insert(0, Target("C\\TGT", "c_tgt", "T"));
    nodes.Insert(0, Source("C\\SRC", "c_src", "X"));
    var ir = AiFirstProducerIrHydrator.Hydrate(Ir(nodes, ("C\\SRC", "C\\TGT")), "odi");
    var read = Must.Exist(ir.CrossMappingReads).Single();
    Check(read.WriterIds.SequenceEqual(["C\\TGT", "A\\TGT"]), $"writers {string.Join(",", read.WriterIds)}");
    Check(read.Notes.SequenceEqual([AiFirstProducerIrHydrator.WritersInSeveralMappingsNote]), $"notes {string.Join(",", read.Notes)}");
  }

  public static void AWriterLaterInTheDocumentIsNoted()
  {
    // B (the reader) comes first in the document: the export states no order between mappings.
    var nodes = TwoMappings();
    nodes = [.. nodes.Skip(2), .. nodes.Take(2)];
    var ir = AiFirstProducerIrHydrator.Hydrate(Ir(nodes), "odi");
    var read = Must.Exist(ir.CrossMappingReads).Single();
    Check(read.Ordered && read.Notes.SequenceEqual([AiFirstProducerIrHydrator.WriterAfterReaderNote]), $"notes {string.Join(",", read.Notes)}");
  }

  public static void AnOrderingThatWouldCloseACycleIsNotAdded()
  {
    // A reads U (B writes it) and writes T; B reads T and writes U.
    var nodes = new List<JsonObject>
    {
      Source("A\\SRC", "a_src", "U"), Target("A\\TGT", "a_tgt", "T"),
      Source("B\\SRC", "b_src", "T"), Target("B\\TGT", "b_tgt", "U"),
    };
    var ir = AiFirstProducerIrHydrator.Hydrate(Ir(nodes, ("A\\SRC", "A\\TGT"), ("B\\SRC", "B\\TGT")), "odi");
    var reads = Must.Exist(ir.CrossMappingReads);
    Check(reads.Count == 2 && reads[0].Ordered && !reads[1].Ordered, $"ordered {string.Join(",", reads.Select(r => r.Ordered))}");
    Check(reads[1].Notes.Contains(AiFirstProducerIrHydrator.OrderingWouldCycleNote), $"notes {string.Join(",", reads[1].Notes)}");
  }

  public static void OtherPlatformsAreUnchanged()
  {
    foreach (var platform in new[] { "hop", "ssis", "pentaho", null })
    {
      Check(AiFirstProducerIrHydrator.Hydrate(Ir(TwoMappings()), platform).CrossMappingReads is null, $"{platform ?? "unstated"}: no reads");
    }

    var (models, reads) = Run(Ir(TwoMappings()), "hop");
    Check(!models.Values.Any(m => m.Contains("depends_on", StringComparison.Ordinal)) && reads is null, "hop: no depends_on, no file");
  }

  private static (Dictionary<string, string> Models, JsonArray? Reads) Run(string ir, string platform)
  {
    var work = Path.Combine(AppContext.BaseDirectory, "cross-mapping-run-" + platform);
    if (Directory.Exists(work))
    {
      Directory.Delete(work, recursive: true);
    }

    Directory.CreateDirectory(work);
    var irPath = Path.Combine(work, "ir.json");
    File.WriteAllText(irPath, ir);
    Program.Run(irPath, Path.Combine(work, "out"), noShim: false, sourceDocument: "x.xml", declaredPlatform: platform);
    var models = Directory.GetFiles(Path.Combine(work, "out"), "*.sql", SearchOption.AllDirectories)
      .Where(f => f.Contains(Path.DirectorySeparatorChar + "models" + Path.DirectorySeparatorChar, StringComparison.Ordinal))
      .ToDictionary(f => Path.GetFileNameWithoutExtension(f), File.ReadAllText);
    var file = Directory.GetFiles(Path.Combine(work, "out"), ProducerCrossMappingReads.FileName, SearchOption.AllDirectories).SingleOrDefault();
    return (models, file is null ? null : Must.Exist(Must.Exist(JsonNode.Parse(File.ReadAllText(file)))["reads"]).AsArray());
  }

  // Mapping A reads X and writes S.T; mapping B reads S.T and writes S.Y.
  private static List<JsonObject> TwoMappings() =>
  [
    Source("A\\SRC", "a_src", "X"), Target("A\\TGT", "a_tgt", "T"),
    Source("B\\SRC", "b_src", "T"), Target("B\\TGT", "b_tgt", "Y"),
  ];

  private static JsonObject Column() => new() { ["Name"] = "A", ["DataType"] = "VARCHAR" };

  private static JsonObject Source(string id, string model, string table) => new()
  {
    ["id"] = id, ["type"] = "Source", ["modelName"] = model,
    ["element"] = new JsonObject
    {
      ["$kind"] = "SourceQualifier", ["Name"] = id.Split('\\')[^1], ["TableName"] = table, ["SchemaName"] = "S",
      ["OutputColumns"] = new JsonArray(Column()),
    },
  };

  private static JsonObject Target(string id, string model, string table) => new()
  {
    ["id"] = id, ["type"] = "Mart", ["modelName"] = model,
    ["element"] = new JsonObject
    {
      ["$kind"] = "TargetTransformation", ["Name"] = id.Split('\\')[^1], ["TableName"] = table, ["SchemaName"] = "S",
      ["TruncateTarget"] = "false", ["OnlyWhenHaveRows"] = "false",
      ["InputColumns"] = new JsonArray(Column()), ["OutputColumns"] = new JsonArray(Column()),
    },
  };

  private static string Ir(List<JsonObject> nodes, params (string From, string To)[] extraEdges)
  {
    var ids = nodes.Select(n => Must.Exist(n["id"]).GetValue<string>()).ToHashSet();
    var edges = new[] { ("A\\SRC", "A\\TGT"), ("B\\SRC", "B\\TGT") }
      .Concat(extraEdges)
      .Distinct()
      .Where(e => ids.Contains(e.Item1) && ids.Contains(e.Item2))
      .Select(e => (JsonNode)new JsonObject { ["from"] = e.Item1, ["to"] = e.Item2 });
    return new JsonObject
    {
      ["nodes"] = new JsonArray(nodes.Select(n => (JsonNode)n.DeepClone()).ToArray()),
      ["edges"] = new JsonArray(edges.ToArray()),
    }.ToJsonString();
  }

  private static void Check(bool condition, string message)
  {
    if (!condition)
    {
      throw new InvalidOperationException("CrossMappingReadTests: " + message);
    }
  }
}
