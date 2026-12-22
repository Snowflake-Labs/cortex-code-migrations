// <copyright file="ProducerUnmappedTargetColumns.cs" company="Snowflake Inc">
//        Copyright (c) 2019-2026 Snowflake Inc. All rights reserved.
// </copyright>

namespace AiFirst.Producer;

using System;
using System.Collections.Generic;
using System.Linq;
using System.Runtime.CompilerServices;
using Mobilize.AnsiSql.AST;
using Mobilize.AnsiSql.Parser;
using Snowflake.SnowConvert.EtlToDbt.DbtGeneration;
using Snowflake.SnowConvert.EtlToDbt.Models;
using Snowflake.SnowConvert.EtlToDbt.Models.Columns;

/// <summary>
/// Fills the target columns the mapping states but does not feed. The engine's mart projects every
/// target column by name, <c>sd.NAME AS NAME</c>; for a column no input carries, that names a column
/// the <c>source_data</c> CTE does not have. The select item becomes a typed NULL, which is what the
/// source's own insert gives a column it does not fill.
/// </summary>
/// <remarks>
/// Opt-in: only when the IR carries <c>unmapped_target_columns_are_null</c>, which a platform table
/// sets when its target states every attribute of the datastore and an attribute with no expression
/// is legitimately unmapped. Elsewhere a by-name column the input lacks is a lineage defect, and
/// turning it into NULL would hide it. Only a plain by-name item is replaced, never a computed one.
/// Each replaced item carries a comment naming the column as unmapped, and stating that the model
/// writes an explicit NULL, so a DEFAULT on the target column is not applied.
/// The columns a mapping does not state at all are not in the IR; they come from the target table.
/// </remarks>
internal static class ProducerUnmappedTargetColumns
{
  /// <summary>Replaces each by-name select item that no input column feeds with a typed NULL.</summary>
  /// <param name="mart">The engine's mart query for the target.</param>
  /// <returns>The adjusted query, or <paramref name="mart"/> when nothing was replaced.</returns>
  internal static MartQueryForDbt Apply(MartQueryForDbt mart)
  {
    var unfed = Unfed(mart.Transformation);
    NotInsertedByElement.TryGetValue(mart.Transformation, out var notInserted);
    var ast = ProducerTargetExpressions.ReplaceItems(mart.SqlQueryAst, item =>
      (notInserted is not null && ItemName(item) is { } cleared && notInserted.Null.Contains(cleared) ? cleared
        : ProducerTargetExpressions.ByName(item)) is { } name && unfed.TryGetValue(name, out var column)
        ? SqlEmit.Instance.ExprAlias(
            new SqlParser().ParseExpr($"CAST(NULL AS {SnowflakeType(column)})", default),
            SqlEmit.Instance.AsClause(SqlEmit.Instance.SimpleName(name), aas: true))
          .ApplyToComments(above: b => b.Add(SqlEmit.Instance.LineComment(
            notInserted?.Null.Contains(name) == true ? NotInsertedMarker(name) : Marker(name))))
        : null);
    var adjusted = ast is null ? mart : mart with { SqlQueryAst = ast };
    return notInserted is { Filled.Count: > 0 }
      && ProducerTargetExpressions.RemoveItems(adjusted.SqlQueryAst, item => ItemName(item) is { } n && notInserted.Filled.Contains(n)) is { } left
      ? adjusted with { SqlQueryAst = left }
      : adjusted;
  }

  // ODI: target attributes whose Insert checkbox is cleared on an append. The INSERT omits them, so one the
  // database fills (DEFAULT or identity) is left out of the projection and any other is NULL, whatever it maps.
  private static readonly ConditionalWeakTable<Transformation, NotInserted> NotInsertedByElement = new();

  /// <summary>Records target columns an appending ODI writer does not insert.</summary>
  /// <param name="target">The target element.</param>
  /// <param name="loadNull">Columns the INSERT omits that take NULL.</param>
  /// <param name="filledByDatabase">Columns the INSERT omits that the database fills.</param>
  internal static void MarkNotInserted(Transformation target, IEnumerable<string> loadNull, IEnumerable<string> filledByDatabase)
  {
    var entry = NotInsertedByElement.GetOrCreateValue(target);
    entry.Null.UnionWith(loadNull);
    entry.Filled.UnionWith(filledByDatabase);
  }

  /// <summary>True when the target has columns an appending ODI writer does not insert.</summary>
  /// <param name="target">The target element.</param>
  /// <returns>Whether <see cref="Apply"/> has columns to null or leave out.</returns>
  internal static bool HasNotInserted(Transformation target) =>
    NotInsertedByElement.TryGetValue(target, out var entry) && entry.Null.Count + entry.Filled.Count > 0;

  private static string? ItemName(SqlExpr item) => item switch
  {
    SqlExprAlias a => a.GetAliasName(),
    _ => ProducerTargetExpressions.ByName(item),
  };

  // Columns read from the target table's DDL that the mapping does not state, per target element. An input
  // that happens to carry the same name does not make one of these mapped: ODI leaves an unstated column
  // unmapped, so it is NULL whatever the inputs hold.
  private static readonly ConditionalWeakTable<Transformation, HashSet<string>> UnstatedByElement = new();

  /// <summary>Records columns of the target table that the mapping does not state.</summary>
  /// <param name="target">The target element they were added to.</param>
  /// <param name="names">The column names.</param>
  internal static void MarkUnstated(Transformation target, IEnumerable<string> names) =>
    UnstatedByElement.GetOrCreateValue(target).UnionWith(names);

  /// <summary>The target columns the mapping states that no input feeds, by name.</summary>
  /// <param name="target">The target's transformation, as the IR states it.</param>
  /// <returns>Each such column once, keyed by its name.</returns>
  internal static Dictionary<string, Column> Unfed(Transformation target)
  {
    var inputs = target.InputColumns.Select(c => c.Name).ToHashSet(StringComparer.OrdinalIgnoreCase);
    if (UnstatedByElement.TryGetValue(target, out var unstated))
    {
      inputs.ExceptWith(unstated);
    }

    NotInsertedByElement.TryGetValue(target, out var notInserted);
    return target.OutputColumns
      .Where(c => notInserted?.Null.Contains(c.Name) == true
        || ((c is not ColumnExpression { Expression: { Length: > 0 } text } || text == c.Name) && !inputs.Contains(c.Name)))
      .GroupBy(c => c.Name, StringComparer.Ordinal)
      .ToDictionary(g => g.Key, g => g.First(), StringComparer.Ordinal);
  }

  /// <summary>The comment above the typed NULL of a column an appending ODI writer does not insert.</summary>
  /// <param name="name">The target column.</param>
  /// <returns>The comment text, without the comment delimiter.</returns>
  internal static string NotInsertedMarker(string name) =>
    $"{name} has its Insert checkbox cleared in the export: ODI's INSERT omits it, so this model writes NULL.";

  /// <summary>The Snowflake type a typed NULL for <paramref name="column"/> is written with.</summary>
  /// <param name="column">The target column.</param>
  /// <returns>The type, as the select item spells it.</returns>
  internal static string TypeOf(Column column) => SnowflakeType(column);

  /// <summary>The comment above a typed NULL, so a reviewer can tell it from a mapped column.</summary>
  /// <param name="name">The target column.</param>
  /// <returns>The comment text, without the comment delimiter.</returns>
  internal static string Marker(string name) =>
    $"{name} is unmapped in the export: no input feeds it, so this model writes an explicit NULL. "
    + "A DEFAULT on the target column is not applied; it would apply only if the column were left out of the insert.";

  // The Snowflake type of the column's declared type, so a rebuilt table does not get a guessed one.
  // DECIMAL(p,s) is NUMBER(p,s); the expression parser reads the first and not the second.
  // A type not listed here is a plain VARCHAR.
  private static string SnowflakeType(Column column)
  {
    var type = column.DataType.Split('.').Last().ToUpperInvariant();
    return type switch
    {
      "NUMBER" or "NUMERIC" or "DECIMAL" or "INTEGER" or "INT" when column.Precision is > 0
        => $"DECIMAL({column.Precision},{column.Scale})",
      "NUMBER" or "NUMERIC" or "DECIMAL" or "INTEGER" or "INT" => "NUMBER",
      "DATE" => "TIMESTAMP_NTZ",
      _ when type.StartsWith("TIMESTAMP", StringComparison.Ordinal) => "TIMESTAMP_NTZ",
      "FLOAT" or "BINARY_DOUBLE" or "BINARY_FLOAT" or "DOUBLE" => "FLOAT",
      _ => "VARCHAR",
    };
  }

  private sealed class NotInserted
  {
    internal HashSet<string> Null { get; } = new(StringComparer.OrdinalIgnoreCase);

    internal HashSet<string> Filled { get; } = new(StringComparer.OrdinalIgnoreCase);
  }
}
