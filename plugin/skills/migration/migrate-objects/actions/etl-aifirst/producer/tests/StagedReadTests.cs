namespace AiFirst.Producer.Tests;

using System;
using System.Linq;
using AiFirst.Producer;

/// <summary>
/// A datastore the mapping writes and then reads (ODI staging): the component after it reads the
/// staged model, not the staged model's own input. Other platforms keep the write's input.
/// </summary>
internal static class StagedReadTests
{
  public static void OdiDownstreamOfAStagedWriteReadsTheStagedModel()
  {
    var ir = AiFirstProducerIrHydrator.Hydrate(Ir, "odi");
    var edge = ir.Pipeline.Edges.Single(e => e.To.Id == "fact");
    Check(edge.From.Id == "st", $"fact reads {edge.From.Id}, expected the staged datastore st");
  }

  public static void OtherPlatformsKeepTheRowsTheWriteReceived()
  {
    foreach (var platform in new[] { "hop", "pentaho", null })
    {
      var ir = AiFirstProducerIrHydrator.Hydrate(Ir, platform);
      var edge = ir.Pipeline.Edges.Single(e => e.To.Id == "fact");
      Check(edge.From.Id == "ext", $"{platform}: fact reads {edge.From.Id}, expected the write's input ext");
    }
  }

  private const string Ir = """
    {
      "nodes": [
        { "id": "ext", "type": "Source", "modelName": "ext",
          "element": { "$kind": "SourceQualifier", "Name": "EXT", "TableName": "EXT",
            "OutputColumns": [{ "Name": "A", "DataType": "VARCHAR" }] } },
        { "id": "st", "type": "Mart", "modelName": "st",
          "element": { "$kind": "TargetTransformation", "Name": "ST", "TableName": "ST",
            "InputColumns": [{ "Name": "A", "DataType": "VARCHAR" }],
            "OutputColumns": [{ "Name": "A", "DataType": "VARCHAR" }] } },
        { "id": "fact", "type": "Mart", "modelName": "fact",
          "element": { "$kind": "TargetTransformation", "Name": "FACT", "TableName": "FACT",
            "InputColumns": [{ "Name": "A", "DataType": "VARCHAR" }],
            "OutputColumns": [{ "Name": "A", "DataType": "VARCHAR" }] } }
      ],
      "edges": [{ "from": "ext", "to": "st" }, { "from": "st", "to": "fact" }]
    }
    """;

  private static void Check(bool condition, string message)
  {
    if (!condition)
    {
      throw new InvalidOperationException("StagedReadTests: " + message);
    }
  }
}
