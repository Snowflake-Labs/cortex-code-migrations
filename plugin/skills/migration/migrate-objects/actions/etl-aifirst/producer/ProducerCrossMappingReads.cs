// <copyright file="ProducerCrossMappingReads.cs" company="Snowflake Inc">
//        Copyright (c) 2019-2026 Snowflake Inc. All rights reserved.
// </copyright>

namespace AiFirst.Producer;

using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;

/// <summary>
/// ODI: orders a read of a table another mapping of the unit writes after the writers' models, and
/// states each such read in <c>cross_mapping_reads.json</c> for the issue detector
/// (see <c>AiFirstProducerIrHydrator.CrossMappingReads.cs</c>).
/// </summary>
internal static class ProducerCrossMappingReads
{
  internal const string FileName = "cross_mapping_reads.json";

  /// <summary>One read as the producer resolved it against the models it wrote.</summary>
  /// <param name="Read">The read the hydrator found.</param>
  /// <param name="ReaderModel">The reader's model; null when it produced none.</param>
  /// <param name="WriterModels">The writers' models it is ordered after. A writer the engine put in another writer's mart has none.</param>
  internal sealed record Resolved(
    AiFirstProducerIrHydrator.CrossMappingRead Read, string? ReaderModel, IReadOnlyList<string> WriterModels);

  /// <summary>The reads of <paramref name="ir"/>, resolved against the models written (node id => model name).</summary>
  internal static IReadOnlyList<Resolved> Resolve(
    AiFirstProducerIrHydrator.HydratedIr ir, IReadOnlyDictionary<string, string> modelNameByNodeId)
    => (ir.CrossMappingReads ?? [])
      .Select(read => new Resolved(
        read,
        modelNameByNodeId.GetValueOrDefault(read.ReaderId),
        read.Ordered
          ? read.WriterIds.Select(w => modelNameByNodeId.GetValueOrDefault(w)).OfType<string>().Distinct(StringComparer.Ordinal).ToList()
          : []))
      .ToList();

  /// <summary>Adds a <c>depends_on</c> line for each writer model to each reader's model file.</summary>
  /// <param name="modelsDir">The dbt project's <c>models</c> directory.</param>
  /// <param name="reads">The resolved reads.</param>
  /// <param name="modelPathByNodeId">Each model's path under <paramref name="modelsDir"/>, by node id.</param>
  internal static void OrderAfterWriters(
    string modelsDir, IReadOnlyList<Resolved> reads, IReadOnlyDictionary<string, string> modelPathByNodeId)
  {
    foreach (var read in reads.Where(r => r.WriterModels.Count > 0))
    {
      if (modelPathByNodeId.GetValueOrDefault(read.Read.ReaderId) is not { } path)
      {
        continue;
      }

      var file = Path.Combine(modelsDir, path);
      File.WriteAllText(file, ProducerTableReads.OrderAfter(File.ReadAllText(file), read.WriterModels));
      Console.WriteLine($"  cross  {read.Read.ReaderId,-30} reads {read.Read.Table} after {string.Join(", ", read.WriterModels)}"
        + (read.Read.Notes.Count == 0 ? string.Empty : $" ({string.Join(", ", read.Read.Notes)})"));
    }
  }

  /// <summary>Writes <c>cross_mapping_reads.json</c> beside the dbt project; nothing when there is no read.</summary>
  internal static void Write(string unitDir, IReadOnlyList<Resolved> reads)
  {
    if (reads.Count == 0)
    {
      return;
    }

    var entries = reads.Select(r => new Dictionary<string, object?>
    {
      ["reader"] = r.Read.ReaderId,
      ["reader_model"] = r.ReaderModel,
      ["table"] = r.Read.Table,
      ["writers"] = r.Read.WriterIds,
      ["writer_models"] = r.WriterModels,
      ["ordered"] = r.Read.Ordered,
      ["notes"] = r.Read.Notes,
    }).ToList();
    File.WriteAllText(
      Path.Combine(unitDir, FileName),
      System.Text.Json.JsonSerializer.Serialize(
        new Dictionary<string, object> { ["reads"] = entries },
        new System.Text.Json.JsonSerializerOptions { WriteIndented = true }) + "\n");
    Console.WriteLine($"cross reads : {FileName} written for {entries.Count} read(s)");
  }
}
