// <copyright file="AiFirstProducerIrHydrator.CrossMappingReads.cs" company="Snowflake Inc">
//        Copyright (c) 2019-2026 Snowflake Inc. All rights reserved.
// </copyright>

namespace AiFirst.Producer;

using System;
using System.Collections.Generic;
using System.Linq;
using System.Text.Json;

/// <summary>
/// ODI: reads of a table that another mapping of the same unit writes.
/// </summary>
/// <remarks>
/// <para>
/// A unit with several mappings is one dbt project. A source datastore has no predecessor in its
/// mapping, so it reads <c>source('raw', T)</c>, and dbt has no edge from the model that writes T in
/// another mapping: it can run the reader first. The read stays a <c>source()</c> (the table is the
/// relation either way) and is ordered after the writers with a <c>depends_on</c> comment; no node or
/// edge is added to the graph.
/// </para>
/// <para>
/// A node's mapping is its id up to the last <c>\</c> (the platform table's <c>key_scope</c>). A
/// mapping's reads of a table it writes itself are not cross-mapping reads. The export states no run
/// order between mappings, so a read whose writer comes later in the document, or whose table more
/// than one other mapping writes, is ordered after every writer and noted. A read whose ordering would
/// close a cycle is not ordered, and noted.
/// </remarks>
internal static partial class AiFirstProducerIrHydrator
{
  /// <summary>The note on a read whose writer's mapping comes after the reader's in the document.</summary>
  internal const string WriterAfterReaderNote = "writer-after-reader-in-document";

  /// <summary>The note on a read of a table that more than one other mapping writes.</summary>
  internal const string WritersInSeveralMappingsNote = "writers-in-several-mappings";

  /// <summary>The note on a read left unordered because its ordering would close a cycle.</summary>
  internal const string OrderingWouldCycleNote = "ordering-would-cycle";

  /// <summary>One source datastore that reads a table another mapping of the unit writes.</summary>
  /// <param name="ReaderId">The source datastore's node id.</param>
  /// <param name="Table">The table, as db.schema.table (the parts the document states).</param>
  /// <param name="WriterIds">The writers in other mappings, in document order.</param>
  /// <param name="Ordered">False when ordering the read would close a cycle.</param>
  /// <param name="Notes">Why the order is not certain; empty when it is.</param>
  internal sealed record CrossMappingRead(
    string ReaderId, string Table, IReadOnlyList<string> WriterIds, bool Ordered, IReadOnlyList<string> Notes);

  /// <summary>The cross-mapping reads of the document, in document order; null when there are none.</summary>
  private static IReadOnlyList<CrossMappingRead>? CrossMappingReadsOf(
    JsonElement root, IReadOnlyDictionary<string, string> superseded)
  {
    var position = new Dictionary<string, int>(StringComparer.Ordinal);
    var writersOf = new Dictionary<(string, string, string), List<string>>();
    var readers = new List<(string Id, (string, string, string) Table)>();
    foreach (var nodeJson in Required(root, "nodes").EnumerateArray())
    {
      var id = RequiredString(nodeJson, "id");
      var mapping = MappingOf(id);
      if (mapping is not null && !position.ContainsKey(mapping))
      {
        position[mapping] = position.Count;
      }

      var elementJson = Required(nodeJson, "element");
      var kind = OptionalString(elementJson, "$kind");
      if (kind is not ("TargetTransformation" or "SourceQualifier") || mapping is null
        || OptionalString(elementJson, "TableName") is not { Length: > 0 })
      {
        continue;
      }

      var table = QualifiedTarget(elementJson);
      if (kind == "SourceQualifier")
      {
        readers.Add((id, table));
      }
      else if (!superseded.ContainsKey(id))
      {
        if (!writersOf.TryGetValue(table, out var writers))
        {
          writersOf[table] = writers = [];
        }

        writers.Add(id);
      }
    }

    // Edges within each mapping, plus the orderings added below, to keep the project acyclic.
    var next = new Dictionary<string, List<string>>(StringComparer.Ordinal);
    var hasPredecessor = new HashSet<string>(StringComparer.Ordinal);
    if (root.TryGetProperty("edges", out var edgesJson) && edgesJson.ValueKind == JsonValueKind.Array)
    {
      foreach (var edge in edgesJson.EnumerateArray())
      {
        var (from, to) = (RequiredString(edge, "from"), RequiredString(edge, "to"));
        Link(next, from, to);
        hasPredecessor.Add(to);
      }
    }

    var reads = new List<CrossMappingRead>();
    foreach (var (readerId, table) in readers.Where(r => !hasPredecessor.Contains(r.Id)))
    {
      var mapping = MappingOf(readerId)!;
      if (!writersOf.TryGetValue(table, out var all) || all.Any(w => MappingOf(w) == mapping))
      {
        // No writer, or the reader's own mapping writes the table: not a cross-mapping read.
        continue;
      }

      var notes = new List<string>();
      if (all.Select(MappingOf).Distinct(StringComparer.Ordinal).Count() > 1)
      {
        notes.Add(WritersInSeveralMappingsNote);
      }

      if (all.Any(w => position[MappingOf(w)!] > position[mapping]))
      {
        notes.Add(WriterAfterReaderNote);
      }

      var ordered = !all.Any(w => Reaches(next, readerId, w));
      if (ordered)
      {
        foreach (var writer in all)
        {
          Link(next, writer, readerId);
        }
      }
      else
      {
        notes.Add(OrderingWouldCycleNote);
      }

      reads.Add(new CrossMappingRead(readerId, QualifiedName(table), all, ordered, notes));
    }

    return reads.Count == 0 ? null : reads;
  }

  /// <summary>The mapping a node belongs to: its id up to the last <c>\</c>; null for a node not scoped by a mapping.</summary>
  internal static string? MappingOf(string id)
    => id.LastIndexOf('\\') is var at and > 0 ? id[..at] : null;

  private static string QualifiedName((string Database, string Schema, string Table) key)
    => string.Join('.', new[] { key.Database, key.Schema, key.Table }.Where(p => p.Length > 0));

  private static void Link(Dictionary<string, List<string>> next, string from, string to)
  {
    if (!next.TryGetValue(from, out var tos))
    {
      next[from] = tos = [];
    }

    tos.Add(to);
  }

  private static bool Reaches(Dictionary<string, List<string>> next, string from, string to)
  {
    var seen = new HashSet<string>(StringComparer.Ordinal) { from };
    var pending = new Stack<string>([from]);
    while (pending.Count > 0)
    {
      var at = pending.Pop();
      if (at == to)
      {
        return true;
      }

      foreach (var n in next.GetValueOrDefault(at) ?? [])
      {
        if (seen.Add(n))
        {
          pending.Push(n);
        }
      }
    }

    return false;
  }
}
