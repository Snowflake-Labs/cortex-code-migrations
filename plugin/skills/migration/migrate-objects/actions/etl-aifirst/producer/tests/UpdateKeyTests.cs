namespace AiFirst.Producer.Tests;

using System;
using System.Linq;
using AiFirst.Producer;

/// <summary>
/// ODI update keys: a writer names its key (UPDATE_KEY) and the producer reads the key's columns from
/// the target table's DDL. Nothing is invented when the DDL does not name it.
/// </summary>
internal static class UpdateKeyTests
{
  // The shapes a target DDL uses: constraints added by ALTER TABLE on named unique indexes, plus
  // an inline named constraint and a bare unique index.
  private const string Ddl = """
    CREATE TABLE "SCH_B"."DIM_A" ("DIM_A_SKEY" NUMBER(10,0) NOT NULL ENABLE, "BUSINESS_UNIT_ID" NUMBER(2,0), "SUB_TYPE" VARCHAR2(12), "TYPE_ID" VARCHAR2(15), "VALUE_ID" VARCHAR2(15));
    CREATE UNIQUE INDEX "SCH_B"."DIM_A_PK" ON "SCH_B"."DIM_A" ("DIM_A_SKEY");
    ALTER TABLE "SCH_B"."DIM_A" ADD CONSTRAINT "DIM_A_PK" PRIMARY KEY ("DIM_A_SKEY") USING INDEX "SCH_B"."DIM_A_PK" ENABLE;
    ALTER TABLE "SCH_B"."DIM_A" ADD CONSTRAINT "DIM_A_UK" UNIQUE ("BUSINESS_UNIT_ID", "SUB_TYPE", "TYPE_ID", "VALUE_ID") ENABLE;
    CREATE TABLE sch_b.store_dim (store_id NUMBER, region VARCHAR2(10), code VARCHAR2(5), CONSTRAINT store_uk UNIQUE (region, code));
    CREATE UNIQUE INDEX sch_b.store_code_ix ON sch_b.store_dim (code DESC, store_id);
    CREATE UNIQUE INDEX sch_b.store_fn_ix ON sch_b.store_dim (UPPER(code));
    CREATE TABLE anon_dim (id NUMBER, PRIMARY KEY (id));
    """;

  public static void AKeyResolvesFromAPrimaryKeyConstraint()
  {
    var sink = Sink(Writer("m", "DIM_A", "PRJ.IKM Oracle Merge", "DIM_A_PK"));
    Check(sink.Keys.SequenceEqual(["DIM_A_SKEY"]), $"keys {string.Join(",", sink.Keys)}");
    Check(sink.KeyIssue is null && Must.Exist(sink.KeyNote).Contains("PRIMARY KEY DIM_A_PK", StringComparison.Ordinal), $"note {sink.KeyNote}");
  }

  public static void AKeyResolvesFromAUniqueConstraintInColumnOrder()
  {
    var sink = Sink(Writer("m", "DIM_A", "PRJ.IKM Oracle Merge", "dim_a_uk"));
    Check(sink.Keys.SequenceEqual(["BUSINESS_UNIT_ID", "SUB_TYPE", "TYPE_ID", "VALUE_ID"]), $"composite keys {string.Join(",", sink.Keys)}");
    var inline = Sink(Writer("m", "STORE_DIM", "PRJ.IKM Oracle Merge", "STORE_UK"));
    Check(inline.Keys.SequenceEqual(["REGION", "CODE"]), $"inline constraint keys {string.Join(",", inline.Keys)}");
  }

  public static void AKeyResolvesFromAUniqueIndex()
  {
    var sink = Sink(Writer("m", "STORE_DIM", "PRJ.IKM Oracle Update", "STORE_CODE_IX"));
    Check(sink.Keys.SequenceEqual(["CODE", "STORE_ID"]), $"index keys {string.Join(",", sink.Keys)}");
    Check(Must.Exist(sink.KeyNote).Contains("UNIQUE INDEX", StringComparison.Ordinal), $"note {sink.KeyNote}");

    // An expression index is not a key of columns.
    Check(Sink(Writer("m", "STORE_DIM", "PRJ.IKM Oracle Update", "STORE_FN_IX")).KeyIssue == "key-not-in-target-ddl", "an expression index is not resolved");
  }

  public static void AnUnnamedOrMissingKeyIsAnIssueAndTheWriteIsUnchanged()
  {
    var plain = Must.Exist(AiFirstProducerIrHydrator.Hydrate(Ir(Writer("m", "ANON_DIM", "PRJ.IKM Oracle Merge", null)), "odi").SinkWritesByNodeId)["m"];
    var sink = Sink(Writer("m", "ANON_DIM", "PRJ.IKM Oracle Merge", "ANON_PK"));
    Check(sink.KeyIssue == "key-not-in-target-ddl" && sink.Keys.Count == 0, $"anonymous PK: {sink.KeyIssue}");
    Check(sink.Mode == plain.Mode && sink.Table == plain.Table, "the write itself is unchanged");
  }

  public static void NamedKeysStayWithinTheWritersSchema()
  {
    var catalog = ProducerTargetKeys.FromText("""
      CREATE TABLE S1.T (A NUMBER NOT NULL, ID NUMBER, CONSTRAINT SHARED_KEY UNIQUE (ID));
      CREATE TABLE S2.T (A NUMBER, ID NUMBER NOT NULL, CONSTRAINT SHARED_KEY UNIQUE (A));
      CREATE UNIQUE INDEX S2.OTHER_KEY ON S2.T (A);
      CREATE TABLE DB1.S1.U (A NUMBER, CONSTRAINT U_KEY UNIQUE (A));
      CREATE TABLE DB2.S1.U (ID NUMBER, CONSTRAINT U_KEY UNIQUE (ID));
      CREATE TABLE V (A NUMBER, CONSTRAINT V_KEY UNIQUE (A));
      """);
    var negative = AiFirstProducerIrHydrator.Hydrate(Ir(Writer("m", "T", "PRJ.IKM Oracle Merge", "OTHER_KEY", schema: "S1")), "odi", catalog);
    var sink = Must.Exist(negative.SinkWritesByNodeId)["m"];
    Check(sink.KeyIssue == "key-not-in-target-ddl" && sink.Keys.Count == 0, "S1 must not borrow S2's key");
    Check(!negative.WriteModesByNodeId.ContainsKey("m"), "an unresolved key must not produce a keyed write");
    var positive = AiFirstProducerIrHydrator.Hydrate(Ir(Writer("m", "T", "PRJ.IKM Oracle Merge", "SHARED_KEY", schema: "S1")), "odi", catalog);
    Check(Must.Exist(positive.SinkWritesByNodeId)["m"].Keys.SequenceEqual(["ID"]), "S1 must use its own columns");
    Check(catalog.Resolve("T", "OTHER_KEY").IssueReason == "key-ambiguous-in-target-ddl", "an unqualified lookup cannot pick a schema by key name");
    Check(catalog.NotNullColumns("S1.T")?.SetEquals(["A"]) == true, "NOT NULL columns stay within S1");
    Check(catalog.NotNullColumns("S3.T") is null, "a missing schema cannot borrow NOT NULL metadata");
    Check(catalog.Resolve("DB2.S1.U", "U_KEY").Columns.SequenceEqual(["ID"]), "the database disambiguates the key");
    Check(catalog.Resolve("S1.U", "U_KEY").IssueReason == "key-ambiguous-in-target-ddl", "a missing database cannot pick either key");
    Check(catalog.Resolve("S1.V", "V_KEY").Columns.SequenceEqual(["A"]), "a single unqualified DDL table is eligible");
  }

  public static void QuotedIdentifiersKeepTheirCase()
  {
    var lower = ProducerTargetKeys.FromText("""
      CREATE TABLE "upper".T (ID NUMBER, OTHER_ID NUMBER, CONSTRAINT TARGET_KEY UNIQUE (ID));
      """);
    var negative = AiFirstProducerIrHydrator.Hydrate(Ir(Writer("m", "T", "PRJ.IKM Oracle Merge", "TARGET_KEY", schema: "UPPER")), "odi", lower);
    var sink = Must.Exist(negative.SinkWritesByNodeId)["m"];
    Check(sink.KeyIssue == "no-target-ddl" && sink.Keys.Count == 0, $"UPPER must not borrow \"upper\"'s key: {sink.KeyIssue}");
    Check(!negative.WriteModesByNodeId.ContainsKey("m"), "an unmatched quoted schema must not produce a keyed write");

    var upper = ProducerTargetKeys.FromText("""
      CREATE TABLE "UPPER".T (ID NUMBER, OTHER_ID NUMBER, CONSTRAINT TARGET_KEY UNIQUE (ID));
      """);
    var positive = AiFirstProducerIrHydrator.Hydrate(Ir(Writer("m", "T", "PRJ.IKM Oracle Merge", "TARGET_KEY", schema: "UPPER")), "odi", upper);
    Check(Must.Exist(positive.SinkWritesByNodeId)["m"].Keys.SequenceEqual(["ID"]), "a quoted all-caps schema is the bare name");
  }

  public static void MissingTargetDdlIsAnIssue()
  {
    Check(Sink(Writer("m", "NOT_THERE", "PRJ.IKM Oracle Merge", "NT_PK")).KeyIssue == "no-target-ddl", "table not in the DDL");
    var none = Must.Exist(AiFirstProducerIrHydrator.Hydrate(Ir(Writer("m", "DIM_A", "PRJ.IKM Oracle Merge", "DIM_A_PK")), "odi").SinkWritesByNodeId)["m"];
    Check(none.KeyIssue == "no-target-ddl" && none.Keys.Count == 0, $"no DDL given: {none.KeyIssue}");
  }

  public static void AKeyedWriterWithoutAnUpdateKeyIsAnIssue()
  {
    foreach (var ikm in new[] { "PRJ.IKM Oracle Merge", "PRJ.IKM Oracle Update", "PRJ.IKM SQL Delete" })
    {
      Check(Sink(Writer("m", "DIM_A", ikm, null)).KeyIssue == "no-update-key", $"{ikm} without UPDATE_KEY");
    }

    foreach (var ikm in new[] { "PRJ.IKM Oracle Insert", null })
    {
      var sink = Sink(Writer("m", "DIM_A", ikm, null));
      Check(sink.KeyIssue is null && sink.KeyNote is null && sink.Keys.Count == 0, $"{ikm ?? "unstated"}: an appending writer needs no key");
    }

    // An appending writer that names a key still gets its columns: they identify a row of the table.
    Check(Sink(Writer("i", "DIM_A", "PRJ.IKM Oracle Insert", "DIM_A_UK")).Keys.Count == 4, "an insert writer's stated key resolves");
  }

  public static void AWriterWithoutAnUpdateKeyUsesItsFlaggedKeyAttributes()
  {
    var sink = Sink(Writer("u", "ST_DIM_A", "PRJ.IKM Oracle Update", null, "VALUE_ID,TYPE_ID,SUB_TYPE,BUSINESS_UNIT_ID"));
    Check(sink.Keys.SequenceEqual(["VALUE_ID", "TYPE_ID", "SUB_TYPE", "BUSINESS_UNIT_ID"]), $"flagged keys {string.Join(",", sink.Keys)}");
    Check(sink.KeySource == "key_indicator" && sink.KeyIssue is null, $"source {sink.KeySource}, issue {sink.KeyIssue}");

    // No DDL is needed: the export states the columns.
    var noDdl = Must.Exist(AiFirstProducerIrHydrator.Hydrate(Ir(Writer("u", "ST_DIM_A", "PRJ.IKM Oracle Update", null, "VALUE_ID")), "odi").SinkWritesByNodeId)["u"];
    Check(noDdl.Keys.SequenceEqual(["VALUE_ID"]) && noDdl.KeySource == "key_indicator", "flagged keys without target DDL");

    // An appending writer matches no rows: its flagged attributes are not read.
    var append = Sink(Writer("i", "ST_DIM_A", "PRJ.IKM Oracle Insert", null, "VALUE_ID"));
    Check(append.Keys.Count == 0 && append.KeySource is null && append.KeyIssue is null, "an appending writer's flags are not keys");
  }

  public static void InvalidKeyColumnsAreRejectedAsAWhole()
  {
    foreach (var flagged in new[] { "VALUE_ID,INVALID NAME", "VALUE_ID,,TYPE_ID", "VALUE_ID,INVALID-NAME" })
    {
      var sink = Sink(Writer("m", "DIM_A", "PRJ.IKM Oracle Merge", null, flagged));
      Check(sink.Keys.Count == 0 && sink.KeyIssue == "invalid-key-identifier", "invalid flags must not produce a partial key");
    }

    var catalog = ProducerTargetKeys.FromText("""
      CREATE TABLE T (ID NUMBER, "INVALID NAME" NUMBER, CONSTRAINT K UNIQUE (ID, "INVALID NAME"));
      """);
    var named = AiFirstProducerIrHydrator.Hydrate(Ir(Writer("m", "T", "PRJ.IKM Oracle Merge", "K", "ID")), "odi", catalog);
    var namedSink = Must.Exist(named.SinkWritesByNodeId)["m"];
    Check(namedSink.KeyIssue == "invalid-key-identifier" && namedSink.Keys.Count == 0, "an unsupported named key must not fall back to a smaller key");
    Check(!named.WriteModesByNodeId.ContainsKey("m"), "invalid keys must not produce a keyed write");
  }

  public static void AResolvedUpdateKeyWinsOverFlaggedAttributes()
  {
    var sink = Sink(Writer("m", "DIM_A", "PRJ.IKM Oracle Merge", "DIM_A_PK", "VALUE_ID,TYPE_ID"));
    Check(sink.Keys.SequenceEqual(["DIM_A_SKEY"]) && sink.KeySource == "update_key", $"keys {string.Join(",", sink.Keys)} from {sink.KeySource}");
  }

  public static void AnUnresolvedUpdateKeyFallsBackToFlaggedAttributesAndKeepsTheIssue()
  {
    var sink = Sink(Writer("m", "ANON_DIM", "PRJ.IKM Oracle Merge", "ANON_PK", "ID"));
    Check(sink.Keys.SequenceEqual(["ID"]) && sink.KeySource == "key_indicator", $"fallback keys {string.Join(",", sink.Keys)}");
    Check(sink.KeyIssue == "key-not-in-target-ddl" && Must.Exist(sink.KeyNote).Contains("KEY_INDICATOR", StringComparison.Ordinal), $"issue {sink.KeyIssue}: {sink.KeyNote}");
    var unflagged = Sink(Writer("m", "ANON_DIM", "PRJ.IKM Oracle Merge", "ANON_PK"));
    Check(unflagged.Keys.Count == 0 && unflagged.KeySource is null, "no flags: no keys");
  }

  public static void OtherPlatformsAreUnchanged()
  {
    foreach (var platform in new[] { "informatica", "ssis", "pentaho", null })
    {
      var sink = Must.Exist(AiFirstProducerIrHydrator.Hydrate(Ir(Writer("m", "DIM_A", "PRJ.IKM Oracle Merge", "DIM_A_PK")), platform, ProducerTargetKeys.FromText(Ddl)).SinkWritesByNodeId)["m"];
      Check(sink.Keys.Count == 0 && sink.KeyIssue is null && sink.KeyNote is null, $"{platform ?? "unstated"}: no update key is read");
      var flagged = Must.Exist(AiFirstProducerIrHydrator.Hydrate(Ir(Writer("m", "DIM_A", "PRJ.IKM Oracle Merge", null, "VALUE_ID")), platform).SinkWritesByNodeId)["m"];
      Check(flagged.Keys.Count == 0 && flagged.KeySource is null, $"{platform ?? "unstated"}: no key attribute is read");
    }
  }

  private static AiFirstProducerIrHydrator.SinkWrite Sink(string writer) =>
    Must.Exist(AiFirstProducerIrHydrator.Hydrate(Ir(writer), "odi", ProducerTargetKeys.FromText(Ddl)).SinkWritesByNodeId).Values.Single();

  private static string Writer(string id, string table, string? ikm, string? updateKey, string? flagged = null, string? schema = null) => $$"""
    { "id": "{{id}}", "type": "Mart", "modelName": "{{id}}_model",
      "element": { "$kind": "TargetTransformation", "Name": "{{id}}", "TableName": "{{table}}",
        {{(schema is null ? "" : $"\"SchemaName\": \"{schema}\",")}}
        {{(ikm is null ? "" : $"\"IkmName\": \"{ikm}\",")}}
        {{(updateKey is null ? "" : $"\"UpdateKey\": \"{updateKey}\",")}}
        {{(flagged is null ? "" : $"\"KeyIndicatorColumns\": \"{flagged}\",")}}
        "InputColumns": [{{Columns}}], "OutputColumns": [{{Columns}}] } }
    """;

  // Every column a key in Ddl names, so a keyed writer writes its keys.
  private static readonly string Columns = string.Join(", ", new[] { "A", "DIM_A_SKEY", "BUSINESS_UNIT_ID", "SUB_TYPE", "TYPE_ID", "VALUE_ID", "REGION", "CODE", "STORE_ID", "ID" }
    .Select(c => $"{{ \"Name\": \"{c}\", \"DataType\": \"VARCHAR\" }}"));

  private static string Ir(params string[] writers) => $$"""
    {
      "ikm_write_strategies": {
        "append": ["IKM Oracle Control Append", "IKM SQL Insert", "IKM Oracle Insert"],
        "merge": ["IKM Oracle Merge"],
        "update": ["IKM Oracle Update"],
        "delete": ["IKM SQL Delete"]
      },
      "nodes": [{{string.Join(",", writers)}}],
      "edges": []
    }
    """;

  private static void Check(bool condition, string message)
  {
    if (!condition)
    {
      throw new InvalidOperationException("UpdateKeyTests: " + message);
    }
  }
}
