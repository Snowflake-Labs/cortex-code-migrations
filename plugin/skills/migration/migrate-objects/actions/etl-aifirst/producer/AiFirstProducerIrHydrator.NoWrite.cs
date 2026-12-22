// <copyright file="AiFirstProducerIrHydrator.NoWrite.cs" company="Snowflake Inc">
//        Copyright (c) 2019-2026 Snowflake Inc. All rights reserved.
// </copyright>

namespace AiFirst.Producer;

using System;
using System.Collections.Generic;
using System.Linq;
using System.Text.Json;
using Snowflake.SnowConvert.EtlToDbt.Models;

/// <summary>
/// ODI: an appending writer that cannot load a row, because the attributes it would have to insert
/// have their Insert checkbox cleared.
/// </summary>
/// <remarks>
/// <para>
/// An IKM's INSERT lists only the target attributes whose Insert checkbox is set (INSERT_INDICATOR,
/// read into <c>NonInsertColumns</c> when cleared). A cleared attribute is not written, so its column
/// takes NULL. When every attribute the writer feeds is cleared, the INSERT names no column; when a
/// cleared attribute is a PRIMARY KEY or NOT NULL column of the target table's DDL, every row it would
/// insert is rejected. Either way ODI loads no row, and the only run that completes is one that writes
/// nothing. An IKM Oracle Insert over a filter on the target table itself can clear the table's
/// primary key column this way.
/// </para>
/// <para>
/// The writer then gets <see cref="TargetWriteKind.NoWrite"/>: its mart stays, so its lineage and
/// filter are still reviewed, and selects no row. Nothing is deleted: ODI states no delete. A cleared
/// attribute that is neither the whole insert nor a required column leaves the append as it was and
/// is stated on the sink (<c>write_note</c>), because ODI then loads the row with that column NULL.
/// A required column with a DEFAULT or identity in its DDL is not a reason to load nothing, but dbt's
/// incremental INSERT names every column of the existing table, so it cannot leave that column to the
/// database: the writer is refused for repair (<see cref="DatabaseFilledRefusal"/>). A cleared column is a typed NULL. A trigger
/// that fills a column is not in the table's DDL and is not seen.
/// </para>
/// </remarks>
internal static partial class AiFirstProducerIrHydrator
{
  /// <summary>Change no row of the table.</summary>
  internal const string NoWriteSinkMode = "none";

  private static (TargetWriteMode? Mode, SinkWrite Sink)? OdiNoWriteOf(SinkWrite sink, Transformation element, JsonElement elementJson, string? strategy, ProducerTargetKeys? targetKeys)
  {
    var cleared = (OptionalString(elementJson, "NonInsertColumns") ?? string.Empty)
      .Split(',', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries)
      .ToHashSet(StringComparer.OrdinalIgnoreCase);
    if (strategy != "append" || cleared.Count == 0 || IsYes(elementJson, "TruncateTarget"))
    {
      return null;
    }

    var written = HydrateColumns(elementJson, "OutputColumns").Select(c => c.Name).ToList();
    var notInserted = written.Where(cleared.Contains).ToList();
    if (notInserted.Count == 0)
    {
      return null;
    }

    if (notInserted.Count == written.Count)
    {
      return (new TargetWriteMode(TargetWriteKind.NoWrite, [], []), sink with
      {
        Mode = NoWriteSinkMode,
        WriteNote = $"no-insertable-column: INSERT_INDICATOR is cleared on every written attribute ({string.Join(", ", notInserted)})",
      });
    }

    var (table, schema, database) = (RequiredString(elementJson, "TableName"), OptionalString(elementJson, "SchemaName"), OptionalString(elementJson, "Database"));
    var required = targetKeys?.NotNullColumns(table, schema, database);
    var filled = targetKeys?.DefaultedColumns(table, schema, database) ?? new HashSet<string>();
    if (required is not null && notInserted.FirstOrDefault(c => required.Contains(c) && !filled.Contains(c)) is { } column)
    {
      return (new TargetWriteMode(TargetWriteKind.NoWrite, [], []), sink with
      {
        Mode = NoWriteSinkMode,
        WriteNote = $"required-column-not-inserted: INSERT_INDICATOR is cleared on {column}, a PRIMARY KEY or NOT NULL column of {sink.Table}",
      });
    }

    // The append then writes what ODI's INSERT does: NULL for a cleared column (DatabaseFilledRefusal took the rest).
    ProducerUnmappedTargetColumns.MarkNotInserted(element, notInserted, []);
    return (null, sink with
    {
      WriteNote = required is null
        ? $"non-insert-columns: INSERT_INDICATOR is cleared on {string.Join(", ", notInserted)}; no target DDL states whether they are required"
        : $"non-insert-columns: INSERT_INDICATOR is cleared on {string.Join(", ", notInserted)}; ODI loads them NULL",
    });
  }

  /// <summary>
  /// Why a writer is refused for repair: a column the database fills (DEFAULT, identity, generated) must
  /// be left out of its INSERT, and dbt's incremental strategies insert every column of the existing table.
  /// </summary>
  /// <param name="elementJson">The writer's IR element.</param>
  /// <param name="platformId">The source platform.</param>
  /// <param name="flowWriter">Whether the KM writes the rows itself.</param>
  /// <param name="strategy">The writer's IKM strategy.</param>
  /// <param name="targetKeys">The target tables' DDL facts.</param>
  /// <returns>The refusal text, or null when the writer converts.</returns>
  internal static string? DatabaseFilledRefusal(JsonElement elementJson, string? platformId, bool flowWriter, string? strategy, ProducerTargetKeys? targetKeys)
  {
    if (OptionalString(elementJson, "$kind") != "TargetTransformation")
    {
      return null;
    }

    var filled = elementJson.TryGetProperty("DatabaseFilledColumns", out var listed) && listed.ValueKind == JsonValueKind.Array
      ? listed.EnumerateArray().Select(c => c.GetString() ?? string.Empty).Where(c => c.Length > 0).ToList()
      : [];
    if (DialectPlatform.IsOdi(platformId) && !flowWriter && strategy == "append" && !IsYes(elementJson, "TruncateTarget")
      && OptionalString(elementJson, "TableName") is { } table && targetKeys is not null)
    {
      var cleared = (OptionalString(elementJson, "NonInsertColumns") ?? string.Empty)
        .Split(',', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries)
        .ToHashSet(StringComparer.OrdinalIgnoreCase);
      var written = HydrateColumns(elementJson, "OutputColumns").Select(c => c.Name).ToList();
      var notInserted = written.Where(cleared.Contains).ToList();
      var (schema, database) = (OptionalString(elementJson, "SchemaName"), OptionalString(elementJson, "Database"));
      var required = targetKeys.NotNullColumns(table, schema, database);
      var defaulted = targetKeys.DefaultedColumns(table, schema, database) ?? new HashSet<string>();

      // Every column cleared, or a required one with no default, already loads no row (OdiNoWriteOf).
      if (notInserted.Count > 0 && notInserted.Count < written.Count
        && !(required is not null && notInserted.Any(c => required.Contains(c) && !defaulted.Contains(c))))
      {
        filled.AddRange(notInserted.Where(defaulted.Contains));
      }
    }

    return filled.Count == 0
      ? null
      : $"database-filled-column-not-inserted: the INSERT must omit {string.Join(", ", filled)} so the table's DEFAULT, "
        + "identity or generated value fills it, and dbt's incremental strategies insert every column of the existing table";
  }
}
