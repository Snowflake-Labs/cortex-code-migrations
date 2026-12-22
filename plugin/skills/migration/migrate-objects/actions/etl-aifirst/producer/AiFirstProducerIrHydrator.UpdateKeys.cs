// <copyright file="AiFirstProducerIrHydrator.UpdateKeys.cs" company="Snowflake Inc">
//        Copyright (c) 2019-2026 Snowflake Inc. All rights reserved.
// </copyright>

namespace AiFirst.Producer;

using System;
using System.Collections.Generic;
using System.Linq;
using System.Text.Json;
using Snowflake.SnowConvert.EtlToDbt.Models;

/// <summary>
/// ODI: the key columns of a writer, from the update key it names and the target table's DDL.
/// </summary>
/// <remarks>
/// An ODI target names its update key (the UPDATE_KEY property, read into <c>UpdateKey</c>): a
/// primary key, unique key or unique index of the target datastore, by name. A project export does
/// not carry the key's columns, so they are read from the target table's DDL in the migration
/// project (<see cref="ProducerTargetKeys"/>). A target that states no UPDATE_KEY may flag its key
/// attributes instead (ODI's Key checkbox, KEY_INDICATOR, read into <c>KeyIndicatorColumns</c>): those
/// are the key a merge, update or delete writer matches on when no update key is set. UPDATE_KEY takes precedence. When it names
/// a key the DDL cannot resolve, the flagged attributes are used and the issue is still stated, since
/// ODI itself would merge on the named key. When neither gives columns and the writer merges, updates
/// or deletes, no key is invented: the write keeps no keys and states why.
/// </remarks>
internal static partial class AiFirstProducerIrHydrator
{
  private const string UpdateKeySource = "update_key";
  private const string KeyIndicatorSource = "key_indicator";
  private const string InvalidKeyIssue = "invalid-key-identifier";
  private const string InvalidKeyNote = "the key contains a column that is not a supported bare Snowflake identifier";

  private static SinkWrite WithUpdateKey(SinkWrite sink, JsonElement elementJson, string? strategy, ProducerTargetKeys? targetKeys)
  {
    var updateKey = OptionalString(elementJson, "UpdateKey");
    // Only a writer that merges, updates or deletes matches rows on its key; an appending writer's
    // flagged attributes change nothing it does.
    var flagged = Combinable(strategy) ? [] : KeyIndicatorColumns(elementJson);
    var invalidFlags = flagged.Any(column => !ProducerTargetKeys.IsBareSqlColumn(column));
    if (string.IsNullOrEmpty(updateKey))
    {
      if (invalidFlags)
      {
        return sink with { Keys = [], KeyIssue = InvalidKeyIssue, KeyNote = InvalidKeyNote };
      }

      if (flagged.Count > 0)
      {
        return sink with { Keys = flagged, KeySource = KeyIndicatorSource, KeyNote = "no UPDATE_KEY; the target attributes flagged as key (KEY_INDICATOR)" };
      }

      return Combinable(strategy)
        ? sink
        : sink with { KeyIssue = "no-update-key", KeyNote = $"the {strategy} writer states no UPDATE_KEY and flags no key attribute (KEY_INDICATOR)" };
    }

    var (issue, detail) = targetKeys is null
      ? ("no-target-ddl", $"UPDATE_KEY {updateKey}: no target DDL was given (--target-ddl)")
      : (null, null);
    if (targetKeys is not null)
    {
      var resolution = targetKeys.Resolve(
        RequiredString(elementJson, "TableName"), updateKey, OptionalString(elementJson, "SchemaName"), OptionalString(elementJson, "Database"));
      if (resolution.IssueReason is null)
      {
        return resolution.Columns.All(ProducerTargetKeys.IsBareSqlColumn)
          ? sink with { Keys = resolution.Columns, KeySource = UpdateKeySource, KeyNote = $"UPDATE_KEY {updateKey}: {resolution.Source}" }
          : sink with { Keys = [], KeyIssue = InvalidKeyIssue, KeyNote = InvalidKeyNote };
      }

      (issue, detail) = (resolution.IssueReason, $"UPDATE_KEY {updateKey}: {resolution.IssueDetail}");
    }

    if (invalidFlags)
    {
      return sink with { Keys = [], KeyIssue = InvalidKeyIssue, KeyNote = InvalidKeyNote };
    }

    return flagged.Count > 0
      ? sink with { Keys = flagged, KeySource = KeyIndicatorSource, KeyIssue = issue, KeyNote = $"{detail}; used the target attributes flagged as key (KEY_INDICATOR) instead" }
      : sink with { KeyIssue = issue, KeyNote = detail };
  }

  private static IReadOnlyList<string> KeyIndicatorColumns(JsonElement elementJson) =>
    OptionalString(elementJson, "KeyIndicatorColumns") is { Length: > 0 } columns
      ? columns.Split(',').Select(column => column.Trim(' ', '\t')).ToList()
      : [];

  /// <summary>
  /// The write mode of an ODI writer that merges, updates or deletes on keys the document states, and
  /// its sink write; null when the writer appends or states no keys (its mart stays the engine's append).
  /// </summary>
  /// <remarks>
  /// The KM's MERGE becomes the engine's incremental <c>merge</c> on the keys, updating every other
  /// written column, with no one-row-per-key filter: Oracle's MERGE, like Snowflake's, inserts every
  /// row of a new key and fails on a key it would update twice; its UPDATE becomes <c>update_only</c> (matching rows only, nothing inserted), and its
  /// DELETE <c>delete_only</c>. Only the columns the writer feeds are updated: a target column it
  /// states with no expression and no input is not part of the KM's UPDATE. A key the writer does not write cannot be matched on: the mart stays the
  /// append it was and the sink states why.
  /// </remarks>
  private static (TargetWriteMode? Mode, SinkWrite Sink)? OdiKeyedWriteOf(SinkWrite sink, Transformation element, JsonElement elementJson, string? strategy)
  {
    if (Combinable(strategy) || sink.Keys.Count == 0)
    {
      return null;
    }

    var written = HydrateColumns(elementJson, "OutputColumns").Select(c => c.Name).ToList();
    if (sink.Keys.FirstOrDefault(k => !written.Contains(k, StringComparer.OrdinalIgnoreCase)) is { } unwritten)
    {
      return (null, sink with
      {
        KeyIssue = sink.KeyIssue ?? "key-not-written",
        KeyNote = $"{sink.KeyNote}; key column '{unwritten}' is not a column this writer writes, so it is written as an append",
      });
    }

    var fed = ProducerFlowWriters.FedColumns(element);
    var updates = written
      .Where(c => !sink.Keys.Contains(c, StringComparer.OrdinalIgnoreCase) && fed.Contains(c))
      .Distinct(StringComparer.OrdinalIgnoreCase)
      .ToList();
    var kind = strategy switch
    {
      "merge" => updates.Count > 0 ? TargetWriteKind.Upsert : TargetWriteKind.InsertOnly,
      "update" when updates.Count > 0 => TargetWriteKind.UpdateOnly,
      "delete" => TargetWriteKind.DeleteOnly,
      _ => (TargetWriteKind?)null,
    };
    if (kind is null)
    {
      return (null, sink with { KeyIssue = sink.KeyIssue ?? "no-update-column", KeyNote = $"{sink.KeyNote}; the update writer writes no column besides its keys" });
    }

    // The KM's MERGE is one set-based statement over the flow table: no row is dropped, and every row
    // of a key the table does not hold is inserted (MEASURED: M_FACT_SITE_SECTION_CUM_INCR, IKM Oracle
    // Merge, session 264 inserted 2819 rows over 169 keys into an empty FACT_SITE_SECTION_CUM).
    var mode = new TargetWriteMode(
      kind.Value, sink.Keys, kind == TargetWriteKind.DeleteOnly ? [] : updates, OneRowPerKey: strategy != "merge");
    return (mode, sink with { Mode = SinkModeName(kind.Value) });
  }
}
