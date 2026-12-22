namespace AiFirst.Producer.Tests;

using System;
using System.Collections.Generic;
using System.Linq;
using AiFirst.Producer;
using Snowflake.SnowConvert.EtlToDbt.Dbt;
using Snowflake.SnowConvert.EtlToDbt.DbtGeneration;
using Snowflake.SnowConvert.EtlToDbt.Models;

/// <summary>
/// ODI writers that merge, update or delete on known keys: the mart writes on them (incremental
/// merge, update_only, delete_only), and a flow writer applies its rows to the shared table in a
/// post_hook. Append writers and writers whose keys are unknown keep the engine's append.
/// </summary>
internal static class OdiKeyedWriteTests
{
  private const string Ddl = """
    CREATE TABLE DIM_A (DIM_A_SKEY NUMBER, TYPE_ID VARCHAR2(15), VALUE_ID VARCHAR2(15), VALUE_DESCR VARCHAR2(50));
    ALTER TABLE DIM_A ADD CONSTRAINT DIM_A_PK PRIMARY KEY (DIM_A_SKEY);
    ALTER TABLE DIM_A ADD CONSTRAINT DIM_A_UK UNIQUE (TYPE_ID, VALUE_ID);
    """;

  public static void AMergeWriterWithAResolvedKeyMergesOnIt()
  {
    var ir = Hydrate(Writer("m", "DIM_A", "PRJ.IKM SQL Merge", "DIM_A_PK"));
    var mode = ir.WriteModesByNodeId["m"];
    Check(mode.Kind == AiFirstProducerIrHydrator.TargetWriteKind.Upsert, $"kind {mode.Kind}");
    Check(mode.KeyColumns.SequenceEqual(["DIM_A_SKEY"]), $"keys {string.Join(",", mode.KeyColumns)}");
    Check(mode.UpdateColumns.SequenceEqual(["TYPE_ID", "VALUE_ID", "VALUE_DESCR"]), $"updates {string.Join(",", mode.UpdateColumns)}");
    Check(Must.Exist(ir.SinkWritesByNodeId)["m"].Mode == "upsert", $"sink {ir.SinkWritesByNodeId["m"].Mode}");
  }

  public static void AMergeWriterKeepsEveryInputRow()
  {
    // The IKM's MERGE is set-based, so the mart merges on the key with no one-row-per-key
    // QUALIFY. The test mart has no query, which the QUALIFY needs: applying it would throw.
    var ir = Hydrate(Writer("m", "DIM_A", "PRJ.IKM SQL Merge", "DIM_A_PK"));
    var mode = ir.WriteModesByNodeId["m"];
    Check(mode.Kind == AiFirstProducerIrHydrator.TargetWriteKind.Upsert && !mode.OneRowPerKey, $"kind {mode.Kind} one-row-per-key {mode.OneRowPerKey}");
    var target = (TargetTransformation)ir.Pipeline.Nodes.Single(n => n.Id == "m").Element;
    var mart = (MartQueryForDbt)ProducerWriteModes.Apply(Mart(target), mode, new List<DbtMacro>());
    Check(mart.SqlQueryAst is null, "the query is not rewritten");
    Check(mart.Metadata.IncrementalStrategy == "merge" && mart.Metadata.UniqueKey is string[] { Length: 1 } key && key[0] == "DIM_A_SKEY", $"strategy {mart.Metadata.IncrementalStrategy}");

    var update = Hydrate(Writer("u", "DIM_A", "PRJ.IKM Oracle Update", null, "TYPE_ID,VALUE_ID")).WriteModesByNodeId["u"];
    Check(update.OneRowPerKey, "an update writer keeps one row per key");
    var row = new AiFirstProducerIrHydrator.TargetWriteMode(AiFirstProducerIrHydrator.TargetWriteKind.Upsert, ["DIM_A_SKEY"], ["VALUE_DESCR"]);
    Check(row.OneRowPerKey, "a row-at-a-time upsert (Hop) keeps one row per key by default");
  }

  public static void AMergeWriterThatFeedsOnlyItsKeyInsertsOnly()
  {
    // dbt reads an empty merge_update_columns as every column; ODI's MERGE then updates nothing.
    var ir = Hydrate("""
      { "id": "m", "type": "Mart", "modelName": "m_model",
        "element": { "$kind": "TargetTransformation", "Name": "m", "TableName": "DIM_A",
          "IkmName": "PRJ.IKM SQL Merge", "UpdateKey": "DIM_A_PK",
          "InputColumns": [{ "Name": "DIM_A_SKEY", "DataType": "NUMBER" }],
          "OutputColumns": [{ "Name": "DIM_A_SKEY", "DataType": "NUMBER" }, { "Name": "VALUE_DESCR", "DataType": "VARCHAR" }] } }
      """);
    var mode = ir.WriteModesByNodeId["m"];
    Check(mode.Kind == AiFirstProducerIrHydrator.TargetWriteKind.InsertOnly && !mode.OneRowPerKey && mode.UpdateColumns.Count == 0, $"kind {mode.Kind} one-row-per-key {mode.OneRowPerKey}");
    var target = (TargetTransformation)ir.Pipeline.Nodes.Single(n => n.Id == "m").Element;
    var mart = (MartQueryForDbt)ProducerWriteModes.Apply(Mart(target), mode, new List<DbtMacro>());
    Check(mart.SqlQueryAst is null && mart.Metadata.IncrementalStrategy == "insert_only", $"strategy {mart.Metadata.IncrementalStrategy}");
  }

  public static void AnUpdateWriterUpdatesMatchingRowsOnly()
  {
    var ir = Hydrate(Writer("u", "DIM_A", "PRJ.IKM Oracle Update", null, "TYPE_ID,VALUE_ID"));
    var mode = ir.WriteModesByNodeId["u"];
    Check(mode.Kind == AiFirstProducerIrHydrator.TargetWriteKind.UpdateOnly, $"kind {mode.Kind}");
    Check(mode.KeyColumns.SequenceEqual(["TYPE_ID", "VALUE_ID"]) && mode.UpdateColumns.SequenceEqual(["DIM_A_SKEY", "VALUE_DESCR"]), "keys and updates");
    Check(Must.Exist(ir.SinkWritesByNodeId)["u"].Mode == "update_only", $"sink {ir.SinkWritesByNodeId["u"].Mode}");
  }

  public static void ADeleteWriterIsADeleteOnlyIncremental()
  {
    var ir = Hydrate(Writer("d", "DIM_A", "PRJ.IKM SQL Delete", "DIM_A_PK"));
    var mode = ir.WriteModesByNodeId["d"];
    Check(Must.Exist(ir.SinkWritesByNodeId)["d"].Mode == "delete", $"sink {ir.SinkWritesByNodeId["d"].Mode}");
    var macros = new List<DbtMacro>();
    var target = (TargetTransformation)ir.Pipeline.Nodes.Single(n => n.Id == "d").Element;
    var mart = (MartQueryForDbt)ProducerWriteModes.Apply(Mart(target), mode, macros);
    Check(mart.Metadata.Materialization == DbtModelMaterialization.Incremental, $"materialized {mart.Metadata.Materialization}");
    Check(mart.Metadata.IncrementalStrategy == "delete_only" && mart.Metadata.UniqueKey is string[] { Length: 1 } key && key[0] == "DIM_A_SKEY", $"strategy {mart.Metadata.IncrementalStrategy}");
    Check(macros.Count == 1, "the delete_only macro ships with the model");
  }

  public static void AppendWritersAndUnknownKeysKeepTheAppend()
  {
    var append = Hydrate(Writer("i", "DIM_A", "PRJ.IKM Oracle Insert", "DIM_A_UK"));
    Check(!append.WriteModesByNodeId.ContainsKey("i") && Must.Exist(append.SinkWritesByNodeId)["i"].Mode == AiFirstProducerIrHydrator.AppendSinkMode, "an insert writer appends");

    var unknown = Hydrate(Writer("m", "DIM_A", "PRJ.IKM SQL Merge", null));
    Check(!unknown.WriteModesByNodeId.ContainsKey("m") && Must.Exist(unknown.SinkWritesByNodeId)["m"].KeyIssue == "no-update-key", "no key: append and the issue");

    var unwritten = Hydrate(Writer("m", "DIM_A", "PRJ.IKM SQL Merge", null, "NOT_WRITTEN"));
    var sink = Must.Exist(unwritten.SinkWritesByNodeId)["m"];
    Check(!unwritten.WriteModesByNodeId.ContainsKey("m") && sink.KeyIssue == "key-not-written" && sink.Mode == AiFirstProducerIrHydrator.AppendSinkMode, $"unwritten key: {sink.KeyIssue} {sink.Mode}");
  }

  public static void OtherPlatformsAreUnchanged()
  {
    foreach (var platform in new[] { "hop", "ssis", null })
    {
      var ir = AiFirstProducerIrHydrator.Hydrate(Ir(Writer("m", "DIM_A", "PRJ.IKM SQL Merge", "DIM_A_PK")), platform, ProducerTargetKeys.FromText(Ddl));
      Check(!ir.WriteModesByNodeId.ContainsKey("m") && Must.Exist(ir.SinkWritesByNodeId)["m"].Mode == AiFirstProducerIrHydrator.AppendSinkMode, $"{platform ?? "unstated"}: append");
    }
  }

  public static void AFlowWriterWithKeysAppliesItsRowsInAPostHook()
  {
    var ir = Hydrate(Writer("u", "DIM_A", "PRJ.IKM Oracle Update", null, "TYPE_ID,VALUE_ID"), Writer("i", "DIM_A", "PRJ.IKM Oracle Insert", null));
    Check(ir.FlowWritersByNodeId is { Count: 1 } flow && flow["u"] == "i", "the update writer is a flow writer");
    Check(!ir.WriteModesByNodeId.ContainsKey("u"), "a flow writer's own relation is not written on the key");
    var target = (TargetTransformation)ir.Pipeline.Nodes.Single(n => n.Id == "u").Element;
    var mart = ProducerFlowWriters.Apply(Mart(target), "dim_a", "i_model", Must.Exist(ir.SinkWritesByNodeId)["u"]);
    var hook = mart.Metadata.PostHook ?? string.Empty;
    Check(mart.Metadata.Materialization == DbtModelMaterialization.Table, $"materialized {mart.Metadata.Materialization}");
    Check(hook.StartsWith("merge into {{ this.database }}.{{ this.schema }}.dim_a as t", StringComparison.Ordinal), $"hook {hook}");
    Check(hook.Contains("on t.TYPE_ID = s.TYPE_ID and t.VALUE_ID = s.VALUE_ID", StringComparison.Ordinal)
      && hook.Contains("when matched then update set t.DIM_A_SKEY = s.DIM_A_SKEY, t.VALUE_DESCR = s.VALUE_DESCR", StringComparison.Ordinal)
      && !hook.Contains("not matched", StringComparison.Ordinal), $"update hook {hook}");
    Check(hook.Contains("qualify row_number() over (partition by TYPE_ID, VALUE_ID", StringComparison.Ordinal), "one row per key");
    Check(Must.Exist(mart.JinjaConfigPreamble).Contains("-- applies: update_only dim_a on TYPE_ID, VALUE_ID", StringComparison.Ordinal), mart.JinjaConfigPreamble);

    var merge = ProducerFlowWriters.ApplyHook("merge", "T", ["K"], ["K", "V"]);
    Check(Must.Exist(merge).EndsWith("when matched then update set t.V = s.V when not matched then insert (K, V) values (s.K, s.V)", StringComparison.Ordinal), $"merge hook {merge}");
    Check(merge.Contains("using {{ this }} as s", StringComparison.Ordinal) && !merge.Contains("qualify", StringComparison.OrdinalIgnoreCase), $"a merge keeps every row of a new key: {merge}");
    Check(ProducerFlowWriters.ApplyHook("merge", "T", ["K"], ["K", "EMP#"]) is null, "an unsupported column gives no hook");
    Check(ProducerFlowWriters.ApplyHook("merge", "T", ["K"], ["K", "{{ x }}"]) is null, "a Jinja column gives no hook");
    Check(ProducerFlowWriters.ApplyHook("merge", "S{{x}}.T", ["K"], ["K", "V"]) is null, "an unsupported table part gives no hook");
    Check(Must.Exist(ProducerFlowWriters.ApplyHook("delete", "T", ["K"], ["K"])).StartsWith("delete from", StringComparison.Ordinal), "delete hook");

    // A writer that names its schema (or database and schema) writes there.
    Check(Must.Exist(ProducerFlowWriters.ApplyHook("update_only", "TGT.T", ["K"], ["K", "V"])).StartsWith("merge into {{ this.database }}.TGT.T as t", StringComparison.Ordinal), "schema-qualified table");
    Check(Must.Exist(ProducerFlowWriters.ApplyHook("update_only", "DB.TGT.T", ["K"], ["K", "V"])).StartsWith("merge into DB.TGT.T as t", StringComparison.Ordinal), "database-qualified table");
    var qualified = ProducerFlowWriters.Apply(Mart(target), "TGT.dim_a", "i_model", Must.Exist(ir.SinkWritesByNodeId)["u"]);
    Check(Must.Exist(qualified.JinjaConfigPreamble).Contains("-- applies: update_only dim_a on", StringComparison.Ordinal), "the applies line names the table the sink names");
  }

  public static void AFlowWriterRefusesAnInvalidKeyWithoutRenderingIt()
  {
    const string invalidKey = "INVALID\nNAME";
    var keys = new[] { "TYPE_ID", invalidKey };
    var ir = Hydrate(Writer("u", "DIM_A", "PRJ.IKM Oracle Update", null, "TYPE_ID"));
    var target = ir.Pipeline.Nodes.Single().Element;
    var sink = Must.Exist(ir.SinkWritesByNodeId)["u"] with { Keys = keys, KeyNote = invalidKey };
    var mart = ProducerFlowWriters.Apply(Mart(target), "DIM_A", "first_model", sink);
    Check(mart.Metadata.PostHook is null, "no hook should be generated");
    var note = mart.JinjaConfigPreamble ?? string.Empty;
    Check(!note.Contains("INVALID", StringComparison.Ordinal) && !note.Contains("-- applies:", StringComparison.Ordinal), note);
    foreach (var mode in new[] { "merge", "update_only", "delete" })
    {
      Check(ProducerFlowWriters.ApplyHook(mode, "DIM_A", keys, ["TYPE_ID", "VALUE_ID"]) is null, $"invalid {mode} key should be refused");
    }
  }

  public static void AColumnTheWriterDoesNotFeedIsNotUpdated()
  {
    // M_DIM_A ST_DIM_A_UPDATE states DIM_A_SKEY with no expression and no input: ODI's UPDATE leaves it.
    var ir = Hydrate(Writer("u", "DIM_A", "PRJ.IKM Oracle Update", null, "TYPE_ID,VALUE_ID", unfedSkey: true));
    Check(ir.WriteModesByNodeId["u"].UpdateColumns.SequenceEqual(["VALUE_DESCR"]), $"updates {string.Join(",", ir.WriteModesByNodeId["u"].UpdateColumns)}");

    var flow = Hydrate(Writer("u", "DIM_A", "PRJ.IKM Oracle Update", null, "TYPE_ID,VALUE_ID", unfedSkey: true), Writer("i", "DIM_A", "PRJ.IKM Oracle Insert", null));
    var target = (TargetTransformation)flow.Pipeline.Nodes.Single(n => n.Id == "u").Element;
    var hook = ProducerFlowWriters.Apply(Mart(target), "dim_a", "i_model", Must.Exist(flow.SinkWritesByNodeId)["u"]).Metadata.PostHook ?? string.Empty;
    Check(hook.EndsWith("when matched then update set t.VALUE_DESCR = s.VALUE_DESCR", StringComparison.Ordinal), $"hook {hook}");
  }

  public static void AReadOfATableAFlowWriterLoadsReadsTheTableAfterEveryWrite()
  {
    // M_DIM_A: FIL_RECENT reads ST_DIM_A after ST_DIM_A_INSERT and ST_DIM_A_UPDATE have written it.
    var ir = AiFirstProducerIrHydrator.Hydrate(
      Ir(
        [Writer("u", "ST_DIM_A", "PRJ.IKM Oracle Update", null, "TYPE_ID,VALUE_ID"), Writer("i", "ST_DIM_A", "PRJ.IKM Oracle Insert", null), Filter("f")],
        """[{ "from": "u", "to": "f" }]"""),
      "odi",
      ProducerTargetKeys.FromText(Ddl));
    var reads = Must.Exist(ProducerTableReads.Of(ir.FlowWritersByNodeId));
    Check(reads.TableWriter("u", "f") == "i" && reads.TableWriter("i", "f") == "i", "a read of either writer reads the first writer's relation, the table");
    Check(reads.TableWriter("i", "u") is null && reads.TableWriter("u", "i") is null, "the writers of the table keep their own reads");
    Check(reads.TableWriter("f", "x") is null, "a node that writes no such table is unchanged");
    Check(reads.AfterWrites("f", ["u"]).SequenceEqual(["u"]) && reads.AfterWrites("f", ["i"]).SequenceEqual(["u"]), "the read runs after every flow writer");
    Check(reads.AfterWrites("u", ["i"]).Count == 0, "a flow writer is not ordered after itself");
    Check(ProducerTableReads.Of(null) is null, "no flow writers: no reads");

    var logger = new CapturingLogger();
    var ctx = new AiFirstProducerDataFlowContext(
      ir.Pipeline, ir.ModelNamesByNodeId, new DbtProjectGenerationContext(new RecordingEwiService(), logger),
      new RecordingEtlAssessmentBuilder(), logger, "c", "c.xml", platformId: "odi", tableReads: reads);
    var element = (string id) => ir.Pipeline.Nodes.Single(n => n.Id == id).Element;
    Check(ctx.GetSourceModelNameForRelation(element("u"), element("f")) == "i_model", "the filter refs the table's model");
    Check(ctx.GetSourceModelName(element("f"), null) == "i_model", $"the incoming model is the table's, not {ctx.GetSourceModelName(element("f"), null)}");

    var text = ProducerTableReads.OrderAfter("select 1", ["u_model"]);
    Check(text == "-- depends_on: {{ ref('u_model') }}\nselect 1", text);
    Check(ProducerTableReads.OrderAfter(text, ["u_model"]) == text, "a named model is not added twice");
  }

  public static void RunFindsANamedKeyAfterADefaultLiteralWithASemicolon()
  {
    var work = System.IO.Path.Combine(AppContext.BaseDirectory, "semicolon-default-run");
    if (System.IO.Directory.Exists(work))
    {
      System.IO.Directory.Delete(work, recursive: true);
    }

    System.IO.Directory.CreateDirectory(work);
    var irPath = System.IO.Path.Combine(work, "ir.json");
    System.IO.File.WriteAllText(irPath, Ir(
      [Source("src", "SRC_A"), Writer("m", "DIM_A", "PRJ.IKM SQL Merge", "DIM_A_PK")], """[{ "from": "src", "to": "m" }]"""));
    var ddl = System.IO.Path.Combine(work, "ddl.sql");
    System.IO.File.WriteAllText(ddl, """
      CREATE TABLE DIM_A (VALUE_DESCR VARCHAR2(50) DEFAULT ';', DIM_A_SKEY NUMBER NOT NULL, TYPE_ID VARCHAR2(15),
        VALUE_ID VARCHAR2(15), CONSTRAINT DIM_A_PK PRIMARY KEY (DIM_A_SKEY));
      """);
    var outDir = System.IO.Path.Combine(work, "out");
    Program.Run(irPath, outDir, noShim: false, sourceDocument: "x.odi", declaredPlatform: "odi", targetDdl: [ddl]);

    var sinks = Must.Exist(System.Text.Json.Nodes.JsonNode.Parse(System.IO.File.ReadAllText(
      System.IO.Directory.GetFiles(outDir, "sink_writes.json", System.IO.SearchOption.AllDirectories).Single())));
    var table = Must.Exist(Must.Exist(sinks["tables"]).AsArray().Single());
    Check(Must.Exist((string?)table["mode"]) == "upsert", table.ToJsonString());
    Check(table.ToJsonString().Contains("\"DIM_A_SKEY\"", StringComparison.Ordinal), table.ToJsonString());
    Check(!table.ToJsonString().Contains("key-not-in-target-ddl", StringComparison.Ordinal), table.ToJsonString());
  }

  private static string Source(string id, string table) => $$"""
    { "id": "{{id}}", "type": "Source", "modelName": "{{id}}",
      "element": { "$kind": "SourceQualifier", "Name": "{{id}}", "TableName": "{{table}}",
        "OutputColumns": [
          { "Name": "DIM_A_SKEY", "DataType": "NUMBER" }, { "Name": "TYPE_ID", "DataType": "VARCHAR" },
          { "Name": "VALUE_ID", "DataType": "VARCHAR" }, { "Name": "VALUE_DESCR", "DataType": "VARCHAR" }] } }
    """;

  private static string Filter(string id) => $$"""
    { "id": "{{id}}", "type": "Intermediate", "modelName": "{{id}}_model",
      "element": { "$kind": "FilterTransformation", "Name": "{{id}}", "FilterConditions": "1 = 1",
        "InputColumns": [{ "Name": "TYPE_ID", "DataType": "VARCHAR" }],
        "OutputColumns": [{ "Name": "TYPE_ID", "DataType": "VARCHAR" }] } }
    """;

  private static AiFirstProducerIrHydrator.HydratedIr Hydrate(params string[] writers) =>
    AiFirstProducerIrHydrator.Hydrate(Ir(writers), "odi", ProducerTargetKeys.FromText(Ddl));

  private static string Writer(string id, string table, string? ikm, string? updateKey, string? flagged = null, bool unfedSkey = false) => $$"""
    { "id": "{{id}}", "type": "Mart", "modelName": "{{id}}_model",
      "element": { "$kind": "TargetTransformation", "Name": "{{id}}", "TableName": "{{table}}",
        {{(ikm is null ? "" : $"\"IkmName\": \"{ikm}\",")}}
        {{(updateKey is null ? "" : $"\"UpdateKey\": \"{updateKey}\",")}}
        {{(flagged is null ? "" : $"\"KeyIndicatorColumns\": \"{flagged}\",")}}
        "InputColumns": [
          {{(unfedSkey ? "" : "{ \"Name\": \"DIM_A_SKEY\", \"DataType\": \"NUMBER\" },")}} { "Name": "TYPE_ID", "DataType": "VARCHAR" },
          { "Name": "VALUE_ID", "DataType": "VARCHAR" }, { "Name": "VALUE_DESCR", "DataType": "VARCHAR" }],
        "OutputColumns": [
          { "Name": "DIM_A_SKEY", "DataType": "NUMBER" }, { "Name": "TYPE_ID", "DataType": "VARCHAR" },
          { "Name": "VALUE_ID", "DataType": "VARCHAR" }, { "Name": "VALUE_DESCR", "DataType": "VARCHAR" }] } }
    """;

  private static string Ir(params string[] writers) => Ir(writers, "[]");

  private static string Ir(string[] writers, string edges) => $$"""
    {
      "ikm_write_strategies": {
        "append": ["IKM Oracle Insert"],
        "merge": ["IKM SQL Merge"],
        "update": ["IKM Oracle Update"],
        "delete": ["IKM SQL Delete"]
      },
      "nodes": [{{string.Join(",", writers)}}],
      "edges": {{edges}}
    }
    """;

  private static MartQueryForDbt Mart(Transformation target) => new(
    SqlQueryAst: null!,
    TransformationName: target.Name,
    Transformation: target,
    Metadata: new DbtArtifactMetadata(
      Tags: [], Materialization: null, PreHook: null, PostHook: null, IncrementalStrategy: null, UniqueKey: null,
      MergeUpdateColumns: null, TargetSchema: null, AliasVar: null, SchemaVar: null, DatabaseVar: null,
      TargetDatabase: null, TargetSchemaIsAbsolute: false, TargetColumnNames: null, UpdateStrategyReplay: null,
      MergeUpdateLegs: null, MergeUpdateLegInsertsUnmatched: false),
    Alias: target.Name + "_model");

  private static void Check(bool condition, string message)
  {
    if (!condition)
    {
      throw new InvalidOperationException("OdiKeyedWriteTests: " + message);
    }
  }
}
