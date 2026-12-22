// <copyright file="ProducerTargetKeys.cs" company="Snowflake Inc">
//        Copyright (c) 2019-2026 Snowflake Inc. All rights reserved.
// </copyright>

namespace AiFirst.Producer;

using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using System.Text.RegularExpressions;

/// <summary>
/// The named keys of the target tables, read from their DDL: PRIMARY KEY and UNIQUE constraints
/// (inline in CREATE TABLE or added by ALTER TABLE) and UNIQUE indexes.
/// </summary>
/// <remarks>
/// An ODI target names its update key (UPDATE_KEY) and nothing more: a project export carries no
/// key definitions (no SnpKey records). The columns of that key are in the target table's DDL,
/// which the migration project already holds as the table's code unit. Resolve the table identity
/// before looking up the key; a matching key name cannot make another schema eligible.
/// </remarks>
internal sealed class ProducerTargetKeys
{
  private const string Identifier = @"(?:""[^""]+""|[A-Za-z_][\w$#]*)";
  private const string QualifiedIdentifier = Identifier + @"(?:\s*\.\s*" + Identifier + ")*";

  private static readonly Regex TableStatement = new(
    @"\b(?:CREATE\s+(?:OR\s+REPLACE\s+)?(?:(?:GLOBAL|LOCAL)\s+)?(?:TEMPORARY\s+|TRANSIENT\s+)?TABLE(?:\s+IF\s+NOT\s+EXISTS)?|ALTER\s+TABLE)\s+(?<table>"
      + QualifiedIdentifier + ")",
    RegexOptions.IgnoreCase | RegexOptions.Compiled);

  private static readonly Regex NamedConstraint = new(
    @"\bCONSTRAINT\s+(?<name>" + QualifiedIdentifier + @")\s+(?<kind>PRIMARY\s+KEY|UNIQUE)\s*\((?<cols>[^)]*)\)",
    RegexOptions.IgnoreCase | RegexOptions.Compiled);

  private static readonly Regex UniqueIndex = new(
    @"\bCREATE\s+UNIQUE\s+INDEX\s+(?<name>" + QualifiedIdentifier + @")\s+ON\s+(?<table>" + QualifiedIdentifier
      + @")\s*\((?<cols>[^)]*)\)",
    RegexOptions.IgnoreCase | RegexOptions.Compiled);

  private static readonly Regex AnyPrimaryKey = new(
    @"\bPRIMARY\s+KEY\s*\((?<cols>[^)]*)\)", RegexOptions.IgnoreCase | RegexOptions.Compiled);

  // A column definition that states NOT NULL or PRIMARY KEY inline.
  private static readonly Regex NotNullColumn = new(
    @"^\s*(?<col>" + Identifier + @")\s+.*?\b(?:NOT\s+NULL|PRIMARY\s+KEY)\b",
    RegexOptions.IgnoreCase | RegexOptions.Singleline | RegexOptions.Compiled);

  // A column definition whose value the database supplies when an INSERT omits it.
  private static readonly Regex DefaultedColumn = new(
    @"^\s*(?<col>" + Identifier + @")\s+.*?(?:\bDEFAULT\b|\bGENERATED\b.*?\bAS\s+IDENTITY\b|\bAUTOINCREMENT\b|\bIDENTITY\b)",
    RegexOptions.IgnoreCase | RegexOptions.Singleline | RegexOptions.Compiled);

  private static readonly HashSet<string> ConstraintWords = new(StringComparer.OrdinalIgnoreCase)
  {
    "CONSTRAINT", "PRIMARY", "UNIQUE", "FOREIGN", "CHECK", "CREATE", "ALTER",
  };

  private static readonly Regex PlainColumn = new(
    @"^(?<col>" + Identifier + @")(?:\s+(?:ASC|DESC))?$", RegexOptions.IgnoreCase | RegexOptions.Compiled);

  private static readonly Regex BareSqlColumn = new(@"\A[A-Za-z_][A-Za-z0-9_$]*\z", RegexOptions.Compiled);

  internal static bool IsBareSqlColumn(string name) => BareSqlColumn.IsMatch(name);

  // (table, key) -> each definition found; a key is usually stated twice in Oracle (the index and the
  // constraint that uses it), with the same columns.
  private readonly Dictionary<(TableIdentity Table, string Key), List<Definition>> keys = new();
  private readonly Dictionary<string, HashSet<TableIdentity>> tablesByName = new(StringComparer.Ordinal);

  // table -> the columns a row must give a value: PRIMARY KEY columns (named or not) and NOT NULL columns.
  private readonly Dictionary<TableIdentity, HashSet<string>> notNull = new();

  // table -> the columns the database fills when an INSERT omits them: DEFAULT and identity columns.
  private readonly Dictionary<TableIdentity, HashSet<string>> defaulted = new();

  private ProducerTargetKeys(IReadOnlyList<string> sources) => this.Sources = sources;

  /// <summary>Gets the DDL paths the catalog was read from, as given.</summary>
  internal IReadOnlyList<string> Sources { get; }

  /// <summary>Gets the number of named keys read.</summary>
  internal int KeyCount => this.keys.Count;

  /// <summary>Reads every <c>.sql</c> file under each path (a file or a directory).</summary>
  /// <param name="paths">DDL files or directories; a path that does not exist is skipped.</param>
  /// <returns>The catalog.</returns>
  internal static ProducerTargetKeys Load(IEnumerable<string> paths)
  {
    var sources = paths.ToList();
    var catalog = new ProducerTargetKeys(sources);
    foreach (var path in sources)
    {
      var files = Directory.Exists(path)
        ? Directory.GetFiles(path, "*.sql", SearchOption.AllDirectories).OrderBy(f => f, StringComparer.Ordinal)
        : File.Exists(path) ? [path] : Enumerable.Empty<string>();
      foreach (var file in files)
      {
        catalog.Add(File.ReadAllText(file), file);
      }
    }

    return catalog;
  }

  /// <summary>Reads DDL text.</summary>
  /// <param name="ddl">One or more statements.</param>
  /// <returns>The catalog.</returns>
  internal static ProducerTargetKeys FromText(string ddl)
  {
    var catalog = new ProducerTargetKeys(["<text>"]);
    catalog.Add(ddl, "<text>");
    return catalog;
  }

  /// <summary>Resolves a key name of a table to its ordered columns.</summary>
  /// <param name="table">The target table (bare or qualified).</param>
  /// <param name="key">The key name the writer states.</param>
  /// <param name="schema">The writer's schema when not part of the table name.</param>
  /// <param name="database">The writer's database when not part of the table name.</param>
  /// <returns>The resolution: columns and where they came from, or why there are none.</returns>
  internal Resolution Resolve(string table, string key, string? schema = null, string? database = null)
  {
    var requested = ParseTable(table, schema, database);
    var (matched, ambiguous) = this.FindTable(requested);
    if (matched is not { } target)
    {
      return ambiguous
        ? new Resolution([], null, "key-ambiguous-in-target-ddl", $"multiple DDL tables match {requested}")
        : new Resolution([], null, "no-target-ddl", $"no DDL for table {requested} in {string.Join(", ", this.Sources)}");
    }

    if (!this.keys.TryGetValue((target, Bare(key)), out var found))
    {
      return new Resolution(
        [], null, "key-not-in-target-ddl",
        $"the DDL of {target} names no PRIMARY KEY, UNIQUE constraint or UNIQUE index {Bare(key)}");
    }

    // A constraint is the key; the index of the same name backs it, so it decides when both exist.
    var constraints = found.Where(d => d.Kind != "UNIQUE INDEX").ToList();
    var deciding = constraints.Count > 0 ? constraints : found;
    var columnSets = deciding.Select(d => string.Join(",", d.Columns)).Distinct(StringComparer.Ordinal).ToList();
    if (columnSets.Count > 1)
    {
      return new Resolution(
        [], null, "key-ambiguous-in-target-ddl",
        $"{target}.{Bare(key)} is stated with different columns: {string.Join(" | ", columnSets)}");
    }

    var chosen = deciding[0];
    return new Resolution(chosen.Columns, $"{chosen.Kind} {Bare(key)} on {target} ({chosen.File})", null, null);
  }

  /// <summary>
  /// The columns of a table that a row cannot leave NULL: its PRIMARY KEY columns, named or not, and
  /// the columns it declares NOT NULL. Null when the DDL does not create the table.
  /// </summary>
  /// <param name="table">The target table (bare or qualified).</param>
  /// <param name="schema">The writer's schema when not part of the table name.</param>
  /// <param name="database">The writer's database when not part of the table name.</param>
  /// <returns>The columns, upper case; null when the table cannot be resolved.</returns>
  internal IReadOnlySet<string>? NotNullColumns(string table, string? schema = null, string? database = null)
  {
    var (matched, _) = this.FindTable(ParseTable(table, schema, database));
    return matched is { } target && this.notNull.TryGetValue(target, out var columns) ? columns : null;
  }

  /// <summary>
  /// The columns of a table that the database fills when an INSERT leaves them out: a DEFAULT or an
  /// identity in their definition. Null when the DDL does not create the table.
  /// </summary>
  /// <param name="table">The target table (bare or qualified).</param>
  /// <param name="schema">The writer's schema when not part of the table name.</param>
  /// <param name="database">The writer's database when not part of the table name.</param>
  /// <returns>The columns, upper case; null when the table cannot be resolved.</returns>
  internal IReadOnlySet<string>? DefaultedColumns(string table, string? schema = null, string? database = null)
  {
    var (matched, _) = this.FindTable(ParseTable(table, schema, database));
    return matched is { } target && this.defaulted.TryGetValue(target, out var columns) ? columns : null;
  }

  private (TableIdentity? Table, bool Ambiguous) FindTable(TableIdentity requested)
  {
    if (!this.tablesByName.TryGetValue(requested.Name, out var sameName))
    {
      return (null, false);
    }

    var compatible = sameName.Where(candidate =>
      Compatible(requested.Schema, candidate.Schema) && Compatible(requested.Database, candidate.Database));
    // Prefer matching explicit qualifiers to missing qualifiers, never to conflicting ones.
    var best = compatible.GroupBy(candidate =>
      (requested.Schema is not null && requested.Schema == candidate.Schema ? 1 : 0)
      + (requested.Database is not null && requested.Database == candidate.Database ? 1 : 0))
      .OrderByDescending(group => group.Key).FirstOrDefault()?.Take(2).ToList();
    return best?.Count switch
    {
      1 => (best[0], false),
      2 => (null, true),
      _ => (null, false),
    };
  }

  private static bool Compatible(string? requested, string? candidate) =>
    requested is null || candidate is null || requested == candidate;

  private static TableIdentity ParseTable(string table, string? schema = null, string? database = null)
  {
    var parts = Regex.Matches(table, Identifier).Select(match => IdentifierIdentity(match.Value)).ToList();
    return new TableIdentity(
      parts.Count >= 1 ? parts[^1] : IdentifierIdentity(table),
      parts.Count >= 2 ? parts[^2] : NormalizeOptional(schema),
      parts.Count >= 3 ? parts[^3] : NormalizeOptional(database));
  }

  // Oracle identity: an unquoted name folds to upper case, a quoted one keeps its exact case, so "upper" is not UPPER.
  internal static string IdentifierIdentity(string? identifier)
  {
    var trimmed = (identifier ?? string.Empty).Trim();
    return IsQuoted(trimmed) ? trimmed[1..^1] : trimmed.ToUpperInvariant();
  }

  private static bool IsQuoted(string identifier) =>
    identifier.Length >= 2 && identifier[0] == '"' && identifier[^1] == '"';

  private static string? NormalizeOptional(string? identifier) =>
    string.IsNullOrWhiteSpace(identifier) ? null : IdentifierIdentity(identifier);

  private void AddTable(TableIdentity table)
  {
    if (!this.tablesByName.TryGetValue(table.Name, out var sameName))
    {
      this.tablesByName[table.Name] = sameName = [];
    }

    sameName.Add(table);
  }

  private static string Bare(string qualified)
  {
    var last = Regex.Matches(qualified, Identifier).Select(m => m.Value).LastOrDefault() ?? qualified;
    return IdentifierIdentity(last);
  }

  private static IReadOnlyList<string>? Columns(string list)
  {
    var columns = new List<string>();
    foreach (var part in list.Split(','))
    {
      var match = PlainColumn.Match(part.Trim());
      if (!match.Success)
      {
        // An expression index is not a key of columns.
        return null;
      }

      columns.Add(IdentifierIdentity(match.Groups["col"].Value));
    }

    return columns.Count == 0 ? null : columns;
  }

  private void Add(string ddl, string file)
  {
    foreach (var statement in Statements(WithoutComments(ddl)))
    {
      var index = UniqueIndex.Match(statement);
      if (index.Success)
      {
        this.Define(index.Groups["table"].Value, index.Groups["name"].Value, "UNIQUE INDEX", index.Groups["cols"].Value, file, false);
        continue;
      }

      var table = TableStatement.Match(statement);
      if (!table.Success)
      {
        continue;
      }

      var identity = ParseTable(table.Groups["table"].Value);
      this.AddTable(identity);
      var masked = WithoutCheckBodies(WithoutLiterals(statement));
      this.AddNotNull(identity, masked);
      foreach (Match constraint in NamedConstraint.Matches(masked))
      {
        var kind = Regex.Replace(constraint.Groups["kind"].Value.ToUpperInvariant(), @"\s+", " ");
        this.Define(table.Groups["table"].Value, constraint.Groups["name"].Value, kind, constraint.Groups["cols"].Value, file, true);
      }
    }
  }

  private void AddNotNull(TableIdentity table, string statement)
  {
    if (!this.notNull.TryGetValue(table, out var columns))
    {
      this.notNull[table] = columns = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
    }

    if (!this.defaulted.TryGetValue(table, out var filled))
    {
      this.defaulted[table] = filled = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
    }

    foreach (Match key in AnyPrimaryKey.Matches(statement))
    {
      columns.UnionWith(Columns(key.Groups["cols"].Value) ?? []);
    }

    foreach (var definition in ColumnDefinitions(statement))
    {
      var match = NotNullColumn.Match(definition);
      var column = match.Success ? match.Groups["col"].Value : null;
      if (column is not null && !ConstraintWords.Contains(column))
      {
        columns.Add(IdentifierIdentity(column));
      }

      var fill = DefaultedColumn.Match(definition);
      var defaultedColumn = fill.Success ? fill.Groups["col"].Value : null;
      if (defaultedColumn is not null && !ConstraintWords.Contains(defaultedColumn))
      {
        filled.Add(IdentifierIdentity(defaultedColumn));
      }
    }
  }

  // The DDL with each -- and /* */ comment replaced by a space, so commented text is never read as a constraint.
  // Comment markers inside a quoted literal or identifier are text.
  private static string WithoutComments(string ddl)
  {
    var text = new StringBuilder(ddl.Length);
    char? quote = null;
    for (var i = 0; i < ddl.Length; i++)
    {
      var c = ddl[i];
      var next = i + 1 < ddl.Length ? ddl[i + 1] : '\0';
      if (quote is not null)
      {
        quote = c == quote ? null : quote;
        text.Append(c);
      }
      else if (c is '\'' or '"')
      {
        quote = c;
        text.Append(c);
      }
      else if (c == '-' && next == '-')
      {
        var end = ddl.IndexOf('\n', i);
        i = end < 0 ? ddl.Length : end - 1;
        text.Append(' ');
      }
      else if (c == '/' && next == '*')
      {
        var end = ddl.IndexOf("*/", i + 2, StringComparison.Ordinal);
        i = end < 0 ? ddl.Length : end + 1;
        text.Append(' ');
      }
      else
      {
        text.Append(c);
      }
    }

    return text.ToString();
  }

  // The statement with each single-quoted literal's content blanked, so CHECK (C <> 'NOT NULL') or
  // DEFAULT 'DEFAULT' never reads as a constraint keyword. Quotes and positions are kept; '' blanks too.
  private static string WithoutLiterals(string statement)
  {
    var text = new StringBuilder(statement.Length);
    char? quote = null;
    foreach (var c in statement)
    {
      if (quote is not null)
      {
        quote = c == quote ? null : quote;
        text.Append(quote == '\'' && c != '\'' ? ' ' : c);
      }
      else
      {
        quote = c is '\'' or '"' ? c : null;
        text.Append(c);
      }
    }

    return text.ToString();
  }

  // The statement with the body of each CHECK (...) blanked, parentheses kept, so a condition such as
  // CHECK (C IS NOT NULL OR ...) never reads as the column's own NOT NULL. Runs after WithoutLiterals.
  private static string WithoutCheckBodies(string statement)
  {
    var text = new StringBuilder(statement);
    foreach (Match check in Regex.Matches(statement, @"\bCHECK\s*\(", RegexOptions.IgnoreCase))
    {
      var depth = 0;
      char? quote = null;
      for (var i = check.Index + check.Length; i < statement.Length; i++)
      {
        var c = statement[i];
        if (quote is not null)
        {
          quote = c == quote ? null : quote;
        }
        else if (c is '\'' or '"')
        {
          quote = c;
        }
        else if (c == '(')
        {
          depth++;
        }
        else if (c == ')' && depth-- == 0)
        {
          break;
        }

        text[i] = c is '\n' ? c : ' ';
      }
    }

    return text.ToString();
  }

  // The statements of the DDL, split on each ; outside a quoted literal or identifier.
  private static IEnumerable<string> Statements(string ddl)
  {
    var start = 0;
    char? quote = null;
    for (var i = 0; i < ddl.Length; i++)
    {
      var c = ddl[i];
      if (quote is not null)
      {
        quote = c == quote ? null : quote;
      }
      else if (c is '\'' or '"')
      {
        quote = c;
      }
      else if (c == ';')
      {
        yield return ddl[start..i];
        start = i + 1;
      }
    }

    yield return ddl[start..];
  }

  // The comma-separated items of a CREATE TABLE's outer parentheses; none for any other statement.
  // Parentheses and commas inside a quoted literal or identifier are text, not structure.
  private static IEnumerable<string> ColumnDefinitions(string statement)
  {
    var create = Regex.Match(statement, @"\bCREATE\b[^(]*\bTABLE\b[^(]*\(", RegexOptions.IgnoreCase);
    if (!create.Success)
    {
      yield break;
    }

    var depth = 0;
    var start = create.Index + create.Length;
    char? quote = null;
    for (var i = start; i < statement.Length; i++)
    {
      var c = statement[i];
      if (quote is not null)
      {
        quote = c == quote ? null : quote;
      }
      else if (c is '\'' or '"')
      {
        quote = c;
      }
      else if (c == '(')
      {
        depth++;
      }
      else if (c == ')' && depth-- == 0)
      {
        yield return statement[start..i];
        yield break;
      }
      else if (c == ',' && depth == 0)
      {
        yield return statement[start..i];
        start = i + 1;
      }
    }
  }

  private void Define(string table, string name, string kind, string columnList, string file, bool tableKnown)
  {
    var columns = Columns(columnList);
    var identity = ParseTable(table);
    if (!tableKnown)
    {
      // A CREATE UNIQUE INDEX states its table, so a split index file makes the table known too.
      this.AddTable(identity);
    }

    if (columns is null)
    {
      return;
    }

    var key = (identity, Bare(name));
    if (!this.keys.TryGetValue(key, out var list))
    {
      this.keys[key] = list = [];
    }

    list.Add(new Definition(kind, columns, Path.GetFileName(file)));
  }

  /// <summary>A key's resolution.</summary>
  /// <param name="Columns">The key's columns in key order; empty when unresolved.</param>
  /// <param name="Source">Which DDL definition gave them; null when unresolved.</param>
  /// <param name="IssueReason">Why there are none (a stable reason token); null when resolved.</param>
  /// <param name="IssueDetail">What was looked for and where; null when resolved.</param>
  internal sealed record Resolution(IReadOnlyList<string> Columns, string? Source, string? IssueReason, string? IssueDetail);

  private readonly record struct TableIdentity(string Name, string? Schema, string? Database)
  {
    public override string ToString() => string.Join(".", new[] { Database, Schema, Name }.Where(part => part is not null));
  }

  private sealed record Definition(string Kind, IReadOnlyList<string> Columns, string File);
}
