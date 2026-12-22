// <copyright file="ProducerFlowWriters.cs" company="Snowflake Inc">
//        Copyright (c) 2019-2026 Snowflake Inc. All rights reserved.
// </copyright>

namespace AiFirst.Producer;

using System;
using System.Collections.Generic;
using System.Linq;
using Snowflake.SnowConvert.EtlToDbt.Dbt;
using Snowflake.SnowConvert.EtlToDbt.DbtGeneration;
using Snowflake.SnowConvert.EtlToDbt.Models;
using Snowflake.SnowConvert.EtlToDbt.Models.Columns;

/// <summary>
/// The mart of an ODI writer that shares its table with another writer and cannot share its model
/// (see <c>AiFirstProducerIrHydrator.FlowWriters.cs</c>).
/// </summary>
/// <remarks>
/// <para>
/// The model holds the rows the writer applies, on a relation named for the model, so a
/// <c>ref()</c> to the writer and Gate A's count both find it. It is ordered after the first
/// writer of the table with a <c>depends_on</c> comment, so whatever reads it runs after both
/// writers.
/// </para>
/// <para>
/// When the writer's keys are known, the KM's write is a post_hook on the table: MERGE (update
/// matching rows, insert the rest), UPDATE (matching rows only) or DELETE on the key columns. UPDATE
/// applies one input row per key; MERGE inserts every row of a key the table does not hold. The model is a <c>table</c>, so it holds this run's rows only, and an
/// <c>-- applies:</c> line states the write for the sinks gate. When the keys are not known the write
/// is not generated, the sink check states the table's write as the KM's, and the integrity gate
/// stays red; the note says why.
/// </para>
/// </remarks>
internal static class ProducerFlowWriters
{
  /// <summary>Gives the mart a relation of its own, orders it after <paramref name="firstModel"/>, and applies or says what it does not do.</summary>
  /// <param name="mart">The engine's mart for the writer, translated under its own model name.</param>
  /// <param name="table">The table the writer loads.</param>
  /// <param name="firstModel">The model of the first writer of that table.</param>
  /// <param name="sink">The writer's sink write, for its mode and key columns; null when there is none.</param>
  /// <returns>The adjusted mart.</returns>
  internal static MartQueryForDbt Apply(
    MartQueryForDbt mart, string table, string firstModel, AiFirstProducerIrHydrator.SinkWrite? sink = null)
  {
    var head =
      $"-- depends_on: {{{{ ref('{firstModel}') }}}}\n"
      + $"-- This ODI writer loads {table}, which another writer loads. dbt cannot hold two models on one\n"
      + "-- relation, so this model holds the rows the writer applies";
    if (sink is not null && sink.Keys.Any(key => !ProducerTargetKeys.IsBareSqlColumn(key)))
    {
      return WithNote(mart, head + ". No post_hook is generated: the key contains an unsupported identifier.");
    }

    var columns = mart.Transformation.OutputColumns.Select(c => c.Name).Distinct(StringComparer.OrdinalIgnoreCase).ToList();
    var fed = FedColumns(mart.Transformation);
    var hook = sink is { Keys.Count: > 0 } ? ApplyHook(sink.Mode, table, sink.Keys, columns, fed) : null;
    if (hook is null)
    {
      var keys = sink is { Keys.Count: > 0 }
        ? $"-- integration KM's UPDATE, MERGE or DELETE on its key columns {string.Join(", ", sink.Keys)}) is not generated.\n"
          + $"-- Keys: {sink.KeyNote}."
        : "-- integration KM's UPDATE, MERGE or DELETE on its key columns) is not generated: "
          + (sink?.KeyNote is { } why ? $"the key columns are not\n-- known ({why})." : "the key columns\n-- are not read.");
      return WithNote(mart, head + ". Applying them to the table (the\n" + keys);
    }

    var note = head + $", and its post_hook applies them to {table}\n"
      + $"-- (the integration KM's {sink!.Mode} on {string.Join(", ", sink.Keys)}). Keys: {sink.KeyNote}.\n"
      + $"-- applies: {sink.Mode} {table.Split('.')[^1]} on {string.Join(", ", sink.Keys)}";
    return WithNote(mart, note) with
    {
      Metadata = mart.Metadata with { Materialization = DbtModelMaterialization.Table, PostHook = hook },
    };
  }

  /// <summary>The statement that applies the model's rows to <paramref name="table"/>, or null for a mode it does not apply.</summary>
  /// <param name="mode">The writer's sink mode.</param>
  /// <param name="table">The table, bare or qualified.</param>
  /// <param name="keys">The key columns.</param>
  /// <param name="columns">Every column the model writes.</param>
  /// <param name="fed">The columns the writer feeds; only these are updated. Null: all of <paramref name="columns"/>.</param>
  internal static string? ApplyHook(
    string mode, string table, IReadOnlyList<string> keys, IReadOnlyList<string> columns, IReadOnlySet<string>? fed = null)
  {
    var parts = table.Split('.');
    if (keys.Count == 0 || keys.Concat(columns).Concat(parts).Any(name => !ProducerTargetKeys.IsBareSqlColumn(name)))
    {
      return null;
    }

    // The table as the writer names it: bare (this model's database and schema), schema.table, or database.schema.table.
    var target = parts.Length switch
    {
      1 => "{{ this.database }}.{{ this.schema }}." + table,
      2 => "{{ this.database }}." + table,
      _ => table,
    };
    var on = string.Join(" and ", keys.Select(k => $"t.{k} = s.{k}"));
    // ODI's MERGE inserts every row of a key the table does not hold; its UPDATE applies one row per key.
    var source = mode == "merge"
      ? "{{ this }}"
      : $"(select * from {{{{ this }}}} qualify row_number() over (partition by {string.Join(", ", keys)} order by {string.Join(", ", columns)}) = 1)";
    var updates = columns.Where(c => !keys.Contains(c, StringComparer.OrdinalIgnoreCase) && (fed is null || fed.Contains(c))).ToList();
    var set = string.Join(", ", updates.Select(c => $"t.{c} = s.{c}"));
    return mode switch
    {
      "update_only" when updates.Count > 0 =>
        $"merge into {target} as t using {source} as s on {on} when matched then update set {set}",
      "merge" => $"merge into {target} as t using {source} as s on {on}"
        + (updates.Count > 0 ? $" when matched then update set {set}" : string.Empty)
        + $" when not matched then insert ({string.Join(", ", columns)}) values ({string.Join(", ", columns.Select(c => "s." + c))})",
      "delete" => $"delete from {target} as t using {{{{ this }}}} as s where {on}",
      _ => null,
    };
  }

  /// <summary>
  /// The target columns the writer feeds: those with an expression, or that an input column of the same
  /// name carries. A target column the writer states and does not feed is not part of the KM's UPDATE.
  /// </summary>
  internal static IReadOnlySet<string> FedColumns(Transformation target)
  {
    var inputs = target.InputColumns.Select(c => c.Name).ToHashSet(StringComparer.OrdinalIgnoreCase);
    return target.OutputColumns
      .Where(c => c is ColumnExpression { Expression: { Length: > 0 } text } && text != c.Name || inputs.Contains(c.Name))
      .Select(c => c.Name)
      .ToHashSet(StringComparer.OrdinalIgnoreCase);
  }

  private static MartQueryForDbt WithNote(MartQueryForDbt mart, string note) => mart with
  {
    JinjaConfigPreamble = mart.JinjaConfigPreamble is { Length: > 0 } existing ? existing + "\n" + note : note,
  };
}

/// <summary>
/// ODI: reads of a table that a flow writer also loads. The table holds its final rows only after every
/// writer has applied its rows, as when ODI's next step reads it, so a read of any writer of that table
/// (outside the writers themselves) is a read of the table: a <c>ref()</c> to the first writer's model,
/// whose relation is the table, ordered after every flow writer with a <c>depends_on</c> comment.
/// </summary>
internal sealed class ProducerTableReads
{
  private readonly Dictionary<string, string> baseOf;
  private readonly Dictionary<string, List<string>> flowsOf;

  private ProducerTableReads(Dictionary<string, string> baseOf, Dictionary<string, List<string>> flowsOf)
  {
    this.baseOf = baseOf;
    this.flowsOf = flowsOf;
  }

  /// <summary>The reads of the tables <paramref name="flowWriters"/> (flow writer id => first writer id) load; null when there are none.</summary>
  internal static ProducerTableReads? Of(IReadOnlyDictionary<string, string>? flowWriters)
  {
    if (flowWriters is not { Count: > 0 })
    {
      return null;
    }

    var baseOf = new Dictionary<string, string>(StringComparer.Ordinal);
    var flowsOf = new Dictionary<string, List<string>>(StringComparer.Ordinal);
    foreach (var (flow, first) in flowWriters)
    {
      baseOf[flow] = first;
      baseOf[first] = first;
      if (!flowsOf.TryGetValue(first, out var flows))
      {
        flowsOf[first] = flows = [];
      }

      flows.Add(flow);
    }

    return new ProducerTableReads(baseOf, flowsOf);
  }

  /// <summary>
  /// The first writer of the table <paramref name="fromId"/> writes, when <paramref name="readerId"/> reads it
  /// and is not itself a writer of that table; otherwise null.
  /// </summary>
  internal string? TableWriter(string fromId, string readerId)
    => this.baseOf.TryGetValue(fromId, out var first)
      && !(this.baseOf.TryGetValue(readerId, out var readerFirst) && readerFirst == first)
        ? first
        : null;

  /// <summary>The flow writers <paramref name="readerId"/> must run after, for the tables it reads from <paramref name="upstreamIds"/>.</summary>
  internal IReadOnlyList<string> AfterWrites(string readerId, IEnumerable<string> upstreamIds)
    => upstreamIds
      .Select(from => this.TableWriter(from, readerId))
      .OfType<string>()
      .Distinct(StringComparer.Ordinal)
      .SelectMany(first => this.flowsOf[first])
      .Distinct(StringComparer.Ordinal)
      .ToList();

  /// <summary>The model text with a <c>depends_on</c> line for each of <paramref name="models"/> it does not already name, ahead of the text.</summary>
  internal static string OrderAfter(string text, IEnumerable<string> models)
    => string.Concat(models
      .Select(m => $"-- depends_on: {{{{ ref('{m}') }}}}\n")
      .Where(line => !text.Contains(line.TrimEnd('\n'), StringComparison.Ordinal))) + text;
}
