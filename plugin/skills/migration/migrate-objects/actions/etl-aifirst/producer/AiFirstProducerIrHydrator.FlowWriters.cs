// <copyright file="AiFirstProducerIrHydrator.FlowWriters.cs" company="Snowflake Inc">
//        Copyright (c) 2019-2026 Snowflake Inc. All rights reserved.
// </copyright>

namespace AiFirst.Producer;

using System;
using System.Collections.Generic;
using System.Linq;
using System.Text.Json;

/// <summary>
/// ODI: which writers of one table cannot share the model of the first writer.
/// </summary>
/// <remarks>
/// The engine puts every writer of a table into the mart of the first one (UNION ALL), and the
/// others produce no model: a <c>ref()</c> to one of them names nothing and Gate A counts it as
/// lost. That is only a faithful reading when every writer appends. An ODI mapping runs one
/// integration KM per target, so a writer that merges, updates or deletes is a separate step that
/// acts on rows the other writer loaded. dbt cannot hold two models on one relation (dbt1005), so
/// such a writer is a <em>flow</em> writer: it gets a model of its own on a relation of its own
/// (the rows the KM applies, like the I$ table it builds), ordered after the first writer.
/// </remarks>
internal static partial class AiFirstProducerIrHydrator
{
  /// <summary>
  /// Maps the id of each flow writer to the id of the first appending writer of its table (the first
  /// writer when none appends). Null when no table
  /// has one. Document order stands for run order, which an export does not state. A writer that
  /// <paramref name="superseded"/> names (a truncating writer whose rows a later one replaces) is
  /// neither a flow writer nor the first writer a flow writer is ordered after: it has no model.
  /// </summary>
  private static IReadOnlyDictionary<string, string>? FlowWritersOf(
    JsonElement root, IReadOnlyDictionary<string, string> superseded)
  {
    var strategies = IkmStrategies(root);
    var byTable = new Dictionary<(string, string, string), List<(string Id, string? Strategy)>>();
    foreach (var nodeJson in Required(root, "nodes").EnumerateArray())
    {
      var elementJson = Required(nodeJson, "element");
      if (OptionalString(elementJson, "$kind") != "TargetTransformation"
        || superseded.ContainsKey(RequiredString(nodeJson, "id")))
      {
        continue;
      }

      var table = QualifiedTarget(elementJson);
      if (!byTable.TryGetValue(table, out var writers))
      {
        byTable[table] = writers = [];
      }

      writers.Add((RequiredString(nodeJson, "id"), StrategyOf(strategies, OptionalString(elementJson, "IkmName"))));
    }

    var flow = new Dictionary<string, string>(StringComparer.Ordinal);
    foreach (var writers in byTable.Values.Where(w => w.Count > 1))
    {
      // The writer the others follow is the first one that only appends: it is the one whose rows the
      // engine's combination inserts. A merge, update or delete writer ahead of it in the document does
      // not make it a flow writer of that one. With no appending writer the first writer stays the base.
      var first = writers.FirstOrDefault(w => Combinable(w.Strategy), writers[0]);
      foreach (var writer in writers.Where(w => w.Id != first.Id))
      {
        // Only a writer that acts on rows needs a model of its own. An append (or unstated) writer
        // stays in the engine's combination, which is what inserts its rows.
        if (!Combinable(writer.Strategy))
        {
          flow.Add(writer.Id, first.Id);
        }
      }
    }

    return flow.Count == 0 ? null : flow;
  }

  /// <summary>
  /// The sink mode a flow writer states for the table it loads. A writer whose KM the table does
  /// not classify, or that appends, never reaches here, because it stays combinable.
  /// </summary>
  private static string FlowSinkMode(string? strategy) => strategy switch
  {
    "update" => "update_only",
    "delete" => "delete",
    "merge" => "merge",
    _ => throw new InvalidOperationException($"a flow writer's KM strategy is merge, update or delete, not '{strategy}'"),
  };

  // A writer with no stated KM, or one that only appends, may share a model: nothing says it acts on rows.
  private static bool Combinable(string? strategy) => strategy is null or "append";

  private static Dictionary<string, string> IkmStrategies(JsonElement root)
  {
    var byName = new Dictionary<string, string>(StringComparer.Ordinal);
    if (root.TryGetProperty("ikm_write_strategies", out var map) && map.ValueKind == JsonValueKind.Object)
    {
      foreach (var strategy in map.EnumerateObject().Where(p => p.Value.ValueKind == JsonValueKind.Array))
      {
        foreach (var name in strategy.Value.EnumerateArray())
        {
          byName[name.GetString() ?? string.Empty] = strategy.Name;
        }
      }
    }

    return byName;
  }

  // The document names the KM as <project>.<KM name>; a global KM carries no project. Same match as
  // scripts/issues/detect.py _ikm_strategy (exact, case-sensitive), so the finding and the model agree.
  private static string? StrategyOf(IReadOnlyDictionary<string, string> strategies, string? ikm)
  {
    if (string.IsNullOrEmpty(ikm))
    {
      return null;
    }

    return strategies.FirstOrDefault(s => ikm.Equals(s.Key, StringComparison.Ordinal)
      || ikm.EndsWith("." + s.Key, StringComparison.Ordinal)).Value;
  }
}
