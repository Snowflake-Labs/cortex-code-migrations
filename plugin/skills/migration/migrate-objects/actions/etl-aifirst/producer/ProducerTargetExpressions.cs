// <copyright file="ProducerTargetExpressions.cs" company="Snowflake Inc">
//        Copyright (c) 2019-2026 Snowflake Inc. All rights reserved.
// </copyright>

namespace AiFirst.Producer;

using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text.RegularExpressions;
using Artinsoft.Common.AST;
using Artinsoft.Common.Tools.PrettyPrinter;
using Mobilize.AnsiSql.AST;
using Mobilize.AnsiSql.Parser;
using Mobilize.AnsiSql.Tools.PrettyPrinter;
using Mobilize.Snow.Issues;
using Snowflake.SnowConvert.EtlToDbt.DbtGeneration;
using Snowflake.SnowConvert.EtlToDbt.Models.Columns;

/// <summary>
/// Computes the target columns the engine's mart projects by name. A target column that states a
/// non-pass-through <see cref="ColumnExpression"/> comes out of the engine as <c>sd.NAME AS NAME</c>,
/// a column its input does not have; the select item is replaced by the expression.
/// </summary>
/// <remarks>
/// <para>
/// Keyed on IR data, not on the platform. Runs before <see cref="ProducerWriteModes"/> so a computed
/// merge key or update column is computed when the write mode reads it.
/// </para>
/// <para>
/// The emitter resolves each reference through field lineage; one it cannot resolve keeps its
/// qualifier. A qualified name, or an expression the parser does not read in full, becomes the
/// unconverted-expression sentinel with an issue, so the model goes to repair rather than
/// selecting the column as is. So does one that parses but may mean something else on Snowflake:
/// a <c>||</c> or <c>''</c> (NULL semantics differ), or a call to a function the platform table does
/// not list in <c>known_functions_identical</c>, or an EXTRACT of a field other than YEAR, MONTH or DAY. A platform whose <c>||</c> reads NULL as the empty
/// string (<c>concat_null_as_empty</c>) gets its concatenation rewritten instead of refused, provided
/// every operand is a string literal or an input column the IR types as a string: Oracle converts any
/// other operand implicitly (a DATE through NLS_DATE_FORMAT), which CONCAT does not reproduce. A qualified <c>&lt;schema&gt;.&lt;sequence&gt;.NEXTVAL</c> is a
/// reference the emitter resolved, not one it could not, but only exactly as it listed it for the node
/// (<c>SequencesUsed</c>, schema included); the text alone never makes a qualified name acceptable. An item the engine already computed is left alone,
/// so once the engine honours <see cref="ColumnExpression"/> this changes nothing.
/// </para>
/// </remarks>
internal static class ProducerTargetExpressions
{
  /// <summary>Replaces each by-name select item of a computed target column.</summary>
  /// <param name="mart">The engine's mart query for the target.</param>
  /// <param name="ctx">Records unconverted expressions and their issues.</param>
  /// <param name="knownIdentical">Functions that mean the same on Snowflake; none when null.</param>
  /// <param name="concatNullAsEmpty">The source's <c>||</c> reads NULL as the empty string.</param>
  /// <param name="sequences">The sequences the emitter listed for this node; none when null.</param>
  /// <returns>The adjusted query, or <paramref name="mart"/> when nothing was replaced.</returns>
  internal static MartQueryForDbt Apply(
    MartQueryForDbt mart, AiFirstProducerDataFlowContext ctx, IReadOnlySet<string>? knownIdentical = null,
    bool concatNullAsEmpty = false, IReadOnlySet<string>? sequences = null)
  {
    var columnTypes = mart.Transformation.InputColumns
      .Where(c => !string.IsNullOrEmpty(c.DataType))
      .GroupBy(c => c.Name, StringComparer.OrdinalIgnoreCase)
      .ToDictionary(g => g.Key, g => g.First().DataType, StringComparer.OrdinalIgnoreCase);
    var computed = mart.Transformation.OutputColumns.OfType<ColumnExpression>()
      .Where(c => c.Expression is { Length: > 0 } text && text != c.Name)
      .GroupBy(c => c.Name)
      .ToDictionary(g => g.Key, g => g.First().Expression);
    var ast = ReplaceItems(mart.SqlQueryAst, item =>
      ByName(item) is { } name && computed.TryGetValue(name, out var text)
        ? Sql.ExprAlias(
          Translate(text, name, ctx, knownIdentical, concatNullAsEmpty, sequences, columnTypes),
          Sql.AsClause(Sql.SimpleName(name), aas: true))
        : null);
    return ast is null ? mart : mart with { SqlQueryAst = ast };
  }

  /// <summary>
  /// Applies <paramref name='replace'/> to each item of the query's final SELECT: the outer SELECT of
  /// the engine's `WITH source_data AS (...) SELECT ...`, or a bare SELECT. Null when no item changed.
  /// </summary>
  internal static ICompound? ReplaceItems(ICompound ast, Func<SqlExpr, SqlExpr?> replace) => ast switch
  {
    SqlSelect select => ReplaceItems(select, replace),
    SqlWithCte { Statement: SqlSelect outer } with => ReplaceItems(outer, replace) is { } rewritten
      ? with.Copy(statement: rewritten)
      : null,
    _ => null,
  };

  private static SqlSelect? ReplaceItems(SqlSelect select, Func<SqlExpr, SqlExpr?> replace)
  {
    var columns = select.SelectBody.Columns.ToBuilder();
    var replaced = 0;
    for (var i = 0; i < columns.Count; i++)
    {
      if (replace(columns[i]) is { } item)
      {
        columns[i] = item;
        replaced++;
      }
    }

    return replaced == 0 ? null : select.Copy(selectBody: select.SelectBody.Copy(columns: columns.Build()));
  }

  /// <summary>
  /// The query's final SELECT without the items <paramref name='remove'/> selects. Null when none matched
  /// or when every item would go, since a SELECT needs at least one.
  /// </summary>
  internal static ICompound? RemoveItems(ICompound ast, Func<SqlExpr, bool> remove) => ast switch
  {
    SqlSelect select => RemoveItems(select, remove),
    SqlWithCte { Statement: SqlSelect outer } with => RemoveItems(outer, remove) is { } rewritten
      ? with.Copy(statement: rewritten)
      : null,
    _ => null,
  };

  private static SqlSelect? RemoveItems(SqlSelect select, Func<SqlExpr, bool> remove)
  {
    var kept = select.SelectBody.Columns.ToBuilder();
    for (var i = kept.Count - 1; i >= 0; i--)
    {
      if (remove(kept[i]))
      {
        kept.RemoveAt(i);
      }
    }

    return kept.Count == select.SelectBody.Columns.Count || kept.Count == 0
      ? null
      : select.Copy(selectBody: select.SelectBody.Copy(columns: kept.Build()));
  }

  internal static SqlExpr Translate(
    string text, string name, AiFirstProducerDataFlowContext ctx, IReadOnlySet<string>? knownIdentical = null,
    bool concatNullAsEmpty = false, IReadOnlySet<string>? sequences = null,
    IReadOnlyDictionary<string, string>? columnTypes = null)
  {
    var known = knownIdentical ?? new HashSet<string>();
    var diverges = MayDiverge(text, known, columnTypes);
    if (concatNullAsEmpty && diverges == ConcatDivergence)
    {
      if (OracleConcat(text, known, columnTypes) is { } rewritten)
      {
        text = rewritten;
        diverges = null;
      }
      else if (SplitConcat(text) is { Count: > 1 } operands && operands.Any(o => !IsStringOperand(o, columnTypes)))
      {
        diverges = NonStringConcatDivergence;
      }
    }

    var parsed = new SqlParser().ParseExpr(text, default);
    if (parsed is not null && OnlyListedSequences(parsed, sequences)
      && Squeeze(Print(parsed)) == Squeeze(text)
      && diverges is null)
    {
      return parsed;
    }

    return ctx.AddIssueToElement(
      ctx.GetDefaultExpressionForNonConvertedExpression(text),
      IssueName.ExceptionThrownWhileConverting,
      diverges is null ? $"Target column expression for '{name}'" : $"Target column expression for '{name}' ({diverges})",
      0,
      ctx.CurrentFileName);
  }

  // True when every qualified name in the expression is a listed `<schema>.<sequence>.NEXTVAL` draw: the
  // qualifier before NEXTVAL must equal, schema included, what the emitter wrote for the node. The parser
  // nests `S.SEQ.NEXTVAL` as `(S.SEQ).NEXTVAL`, so the parts inside an accepted draw are not names of their own.
  private static bool OnlyListedSequences(SqlExpr parsed, IReadOnlySet<string>? sequences)
  {
    var names = (parsed as SqlQualifiedNameExprBase is { } self ? [self] : Enumerable.Empty<SqlQualifiedNameExprBase>())
      .Concat(((Compound)(object)parsed).Descendants(false).OfType<SqlQualifiedNameExprBase>())
      .ToList();
    if (sequences is not { Count: > 0 })
    {
      return names.Count == 0;
    }

    var listed = sequences.Select(Unquoted).ToHashSet(StringComparer.OrdinalIgnoreCase);
    var draws = names.Where(n => SequenceReference.Match(Print(n)) is { Success: true } m && listed.Contains(Unquoted(m.Groups[1].Value)))
      .ToHashSet<SqlQualifiedNameExprBase>(ReferenceEqualityComparer.Instance);
    var parts = draws.SelectMany(d => ((Compound)(object)d).Descendants(false).OfType<SqlQualifiedNameExprBase>())
      .ToHashSet<SqlQualifiedNameExprBase>(ReferenceEqualityComparer.Instance);
    return names.All(n => draws.Contains(n) || parts.Contains(n));
  }

  // A sequence reference without whitespace and quotes, so `"S" . "SEQ"` and `S.SEQ` compare equal.
  private static string Unquoted(string reference) => Regex.Replace(reference, @"[\s""]", string.Empty);

  private static readonly Regex SequenceReference = new(
    @"^\s*((?:(?:""[^""]+""|[A-Za-z_][\w$#]*)\s*\.\s*)?(?:""[^""]+""|[A-Za-z_][\w$#]*))\s*\.\s*NEXTVAL\s*$",
    RegexOptions.IgnoreCase | RegexOptions.CultureInvariant | RegexOptions.Compiled);

  // What parses unchanged can still mean something else on Snowflake: `||` and `''` treat NULL
  // differently, a function is trusted only when the platform table lists it (EXTRACT only for
  // YEAR, MONTH and DAY), and `+`/`-` on an
  // Oracle DATE column (a TIMESTAMP_NTZ on Snowflake) adds days only on Oracle.
  private static string? MayDiverge(
    string text, IReadOnlySet<string> knownIdentical, IReadOnlyDictionary<string, string>? columnTypes = null)
  {
    if (StringLiteral.Matches(text).Any(m => m.Value == "''"))
    {
      return "empty string literal";
    }

    var code = StringLiteral.Replace(text, "'x'");
    if (code.Contains("||", StringComparison.Ordinal))
    {
      return ConcatDivergence;
    }

    if (DateArithmeticColumn(code, columnTypes) is { } dateColumn)
    {
      return $"date arithmetic on DATE column '{dateColumn}'";
    }

    return FunctionCall.Matches(code).Select(m => (Qualifier: m.Groups[1].Value, Name: m.Groups[2].Value))
      .Where(f => f.Qualifier.Length > 0 || f.Name.StartsWith('"') || !KeywordsBeforeParenthesis.Contains(f.Name))
      .Where(f => !IsKnownCall(f.Qualifier, f.Name, knownIdentical))
      .Select(f => f.Qualifier + f.Name).FirstOrDefault() is { } unknown
      ? $"function '{unknown}'"
      : ExtractCall.Matches(code).Select(m => m.Groups["field"].Value)
        .FirstOrDefault(field => !ExtractFields.Contains(field)) is { } other
        ? $"EXTRACT field '{other}'"
        : null;
  }

  // EXTRACT is listed for the fields both sides agree on (platform_odi.json `_functions_note`:
  // YEAR, MONTH, DAY of a date or timestamp); any other field, e.g. TIMEZONE_ABBR, differs or fails.
  private static readonly HashSet<string> ExtractFields = new(StringComparer.OrdinalIgnoreCase) { "YEAR", "MONTH", "DAY" };

  // An EXTRACT call and its `<field> FROM` head; the field is empty when the call has no such head.
  private static readonly Regex ExtractCall = new(
    @"(?<![\w$#"".])(?:""EXTRACT""|EXTRACT)\s*\(\s*(?:(?<field>[A-Za-z_][\w$#]*)\s+FROM\b)?",
    RegexOptions.Compiled | RegexOptions.IgnoreCase | RegexOptions.CultureInvariant);

  // Oracle folds an unquoted name to upper case and keeps a quoted one exactly: `"UPPER"(` is UPPER,
  // `"upper"(` is not. A schema- or package-qualified call is never a listed built-in.
  private static bool IsKnownCall(string qualifier, string name, IReadOnlySet<string> knownIdentical) =>
    qualifier.Length == 0 && (name.StartsWith('"')
      ? name[1..^1] is var inner && inner == inner.ToUpperInvariant() && knownIdentical.Contains(inner)
      : knownIdentical.Contains(name));

  // Words a `(` can follow without being a call: `STATUS IN ('A')`, `NOT (A = B) AND (C > 1)`.
  private static readonly HashSet<string> KeywordsBeforeParenthesis = new(StringComparer.OrdinalIgnoreCase)
  {
    "IN", "NOT", "AND", "OR", "WHEN", "THEN", "ELSE", "EXISTS", "ANY", "ALL",
  };

  // The first column typed ORACLE.DATE that is an operand of `+` or `-`, also through parentheses or
  // a call's closing parenthesis (`(D) + 1`, `TRUNC(D) - 1`). A compound operand (a parenthesis, CASE
  // or call) beside `+`/`-` in an expression naming a DATE column is refused too; null when neither.
  private static string? DateArithmeticColumn(string code, IReadOnlyDictionary<string, string>? columnTypes)
  {
    if (columnTypes is null || (!code.Contains('+') && !code.Contains('-')))
    {
      return null;
    }

    var dateColumns = columnTypes
      .Where(c => c.Value.Split('.').Last().Equals("DATE", StringComparison.OrdinalIgnoreCase))
      .Select(c => c.Key)
      .ToList();
    var direct = dateColumns.FirstOrDefault(column => Regex.IsMatch(
      code,
      $@"(?:[+-][\s(]*""?{Regex.Escape(column)}""?(?![\w$#])|(?<![\w$#.])""?{Regex.Escape(column)}""?[\s)]*[+-])",
      RegexOptions.IgnoreCase | RegexOptions.CultureInvariant));
    if (direct is not null)
    {
      return direct;
    }

    var unquoted = StringLiteral.Replace(code, "''");
    return CompoundArithmetic.IsMatch(unquoted)
      ? dateColumns.FirstOrDefault(column => Regex.IsMatch(
        unquoted,
        $@"(?<![\w$#])""?{Regex.Escape(column)}""?(?![\w$#])",
        RegexOptions.IgnoreCase | RegexOptions.CultureInvariant))
      : null;
  }

  // `+`/`-` beside a parenthesized, CASE or call operand: `(CASE ... END) + 30`, `30 - NVL(D, X)`.
  private static readonly Regex CompoundArithmetic = new(
    @"(?:\)|\bEND\b)\s*[+-]|[+-]\s*(?:\(|\bCASE\b|[A-Za-z_][\w$#]*\s*\()",
    RegexOptions.Compiled | RegexOptions.IgnoreCase | RegexOptions.CultureInvariant);

  private const string ConcatDivergence = "'||' concatenation";

  private const string NonStringConcatDivergence = "'||' concatenation of an operand not typed as a string";

  private static readonly HashSet<string> StringTypes = new(StringComparer.OrdinalIgnoreCase)
  {
    "VARCHAR2", "VARCHAR", "NVARCHAR2", "NVARCHAR", "CHAR", "NCHAR", "CHARACTER", "STRING", "TEXT",
  };

  // A string literal, or a bare input column the IR types as a string. Anything else (a NUMBER, a DATE,
  // an untyped expression) Oracle converts implicitly and CONCAT does not, so it is not rewritten.
  private static bool IsStringOperand(string operand, IReadOnlyDictionary<string, string>? columnTypes)
  {
    var trimmed = operand.Trim();
    if (WholeStringLiteral.IsMatch(trimmed))
    {
      return true;
    }

    return BareColumn.IsMatch(trimmed)
      && columnTypes is not null
      && columnTypes.TryGetValue(trimmed.Trim('"'), out var type)
      && StringTypes.Contains(type.Split('.').Last());
  }

  private static readonly Regex WholeStringLiteral = new(@"^'(?:[^']|'')*'$", RegexOptions.Compiled);

  private static readonly Regex BareColumn = new(@"^(?:""[^""]+""|[A-Za-z_][\w$#]*)$", RegexOptions.Compiled);

  // Oracle skips a NULL operand of `||` and reads an empty result as NULL; COALESCE each operand and
  // NULLIF the result. Null when an operand would itself diverge, is not a string, or the operands cannot be split.
  private static string? OracleConcat(string text, IReadOnlySet<string> known, IReadOnlyDictionary<string, string>? columnTypes)
  {
    var operands = SplitConcat(text);
    if (operands is not { Count: > 1 }
      || operands.Any(o => o.Length == 0 || MayDiverge(o, known, columnTypes) is not null || !IsStringOperand(o, columnTypes)))
    {
      return null;
    }

    return "NULLIF(CONCAT(" + string.Join(", ", operands.Select(o => $"COALESCE({o}, '')")) + "), '')";
  }

  // Splits on `||` outside string literals and parentheses; null when they do not balance.
  private static List<string>? SplitConcat(string text)
  {
    var parts = new List<string>();
    var depth = 0;
    var start = 0;
    for (var i = 0; i < text.Length; i++)
    {
      switch (text[i])
      {
        case '\'':
          var close = text.IndexOf('\'', i + 1);
          while (close >= 0 && close + 1 < text.Length && text[close + 1] == '\'')
          {
            close = text.IndexOf('\'', close + 2);
          }

          if (close < 0)
          {
            return null;
          }

          i = close;
          break;
        case '(':
          depth++;
          break;
        case ')':
          if (--depth < 0)
          {
            return null;
          }

          break;
        case '|' when depth == 0 && i + 1 < text.Length && text[i + 1] == '|':
          parts.Add(text[start..i].Trim());
          start = i + 2;
          i++;
          break;
      }
    }

    if (depth != 0)
    {
      return null;
    }

    parts.Add(text[start..].Trim());
    return parts;
  }

  private static readonly Regex StringLiteral = new("'(?:[^']|'')*'", RegexOptions.Compiled);

  // A call's name, bare or quoted, with any `schema.`/`"PKG".` qualifier in group 1.
  private static readonly Regex FunctionCall = new(
    @"(?<![\w$#"".])((?:(?:""(?:[^""]|"""")+""|[A-Za-z_][\w$#]*)\s*\.\s*)*)(""(?:[^""]|"""")+""|[A-Za-z_][\w$#]*)\s*\(",
    RegexOptions.Compiled);

  // The engine writes a target column by name: `sd.NAME AS NAME` under a CTE, a bare `NAME` otherwise.
  internal static string? ByName(SqlExpr item) => item switch
  {
    SqlExprAlias { Expr: SqlExprName n } a when n.GetName(NameFormat.Name) == a.GetAliasName() => a.GetAliasName(),
    SqlExprName n => n.GetName(NameFormat.Name),
    _ => null,
  };

  internal static string Print(SqlExpr expr)
  {
    var w = new StringWriter();
    SqlPrettyPrinter.Instance.Print(expr, w, PrettyPrinterOptions.Spaced(3, 3, maxLineLength: 1000));
    return w.ToString();
  }

  private static string Squeeze(string s) => string.Concat(s.Where(c => !char.IsWhiteSpace(c)));

  private static SqlEmit Sql => SqlEmit.Instance;
}
