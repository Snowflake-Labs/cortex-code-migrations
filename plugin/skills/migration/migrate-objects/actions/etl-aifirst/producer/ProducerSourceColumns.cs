// <copyright file="ProducerSourceColumns.cs" company="Snowflake Inc">
//        Copyright (c) 2019-2026 Snowflake Inc. All rights reserved.
// </copyright>

namespace AiFirst.Producer;

using System;
using System.Linq;
using Mobilize.AnsiSql.AST;
using Snowflake.SnowConvert.EtlToDbt.DbtGeneration;
using Snowflake.SnowConvert.EtlToDbt.Models.Columns;

/// <summary>
/// Reads the columns of a table source that the engine's staging model projects as NULL. A
/// <c>SourceQualifier</c> whose IR states the table it reads comes out of the engine as
/// <c>SELECT null AS COL, ... FROM source(...)</c>; each such item becomes the column itself.
/// </summary>
/// <remarks>
/// Opt-in: only for a node in <c>TableColumnReadsByNodeId</c>, which the hydrator fills when the IR
/// carries <c>source_reads_table_columns</c> (a platform table sets it when its sources can never
/// carry a query) and the element states its table and no query text. Elsewhere a stated table can
/// sit beside a query (a Talend input states both), and selecting the table's columns would drop
/// what the query does. Only plain columns, never a <see cref="ColumnExpression"/>. An item the
/// engine already reads is left alone, so once the engine reads the columns this changes nothing.
/// </remarks>
internal static class ProducerSourceColumns
{
  /// <summary>Replaces each NULL item of a stated table column with the column.</summary>
  /// <param name="staging">The engine's staging query for a table source.</param>
  /// <returns>The adjusted query, or <paramref name="staging"/> when nothing was replaced.</returns>
  internal static StagingQueryForDbt Apply(StagingQueryForDbt staging)
  {
    var columns = staging.Transformation.OutputColumns
      .Where(c => c is not ColumnExpression)
      .Select(c => c.Name)
      .ToHashSet(StringComparer.Ordinal);
    var ast = ProducerTargetExpressions.ReplaceItems(staging.SqlQueryAst, item =>
      item is SqlExprAlias { Expr: SqlLiteralExpr literal } alias
        && columns.Contains(alias.GetAliasName())
        && ProducerTargetExpressions.Print(literal).Trim().Equals("null", StringComparison.OrdinalIgnoreCase)
        ? SqlEmit.Instance.SingleNameExpr(SqlEmit.Instance.IdentMultipleLines(alias.GetAliasName()))
        : null);
    return ast is null ? staging : staging with { SqlQueryAst = ast };
  }
}
