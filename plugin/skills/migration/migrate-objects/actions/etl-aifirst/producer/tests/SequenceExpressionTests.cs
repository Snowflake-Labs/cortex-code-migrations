namespace AiFirst.Producer.Tests;

using System;
using System.Collections.Generic;
using AiFirst.Producer;
using Microsoft.Extensions.Logging.Abstractions;
using Snowflake.SnowConvert.EtlToDbt.Dag;
using Snowflake.SnowConvert.EtlToDbt.DbtGeneration;
using Snowflake.SnowConvert.EtlToDbt.Models;

/// <summary>
/// A qualified name is an unresolved reference, except <c>&lt;schema&gt;.&lt;sequence&gt;.NEXTVAL</c> for a
/// sequence the emitter listed for the node.
/// </summary>
internal static class SequenceExpressionTests
{
  private const string Sentinel = "__PRODUCER_EXPRESSION" + "_NOT_CONVERTED__";

  public static void AListedSequenceIsAcceptedWithItsSchema()
  {
    var listed = Listed("S.SEQ_X");
    foreach (var text in new[] { "S.SEQ_X.NEXTVAL", "s.seq_x.nextval", "\"S\".\"SEQ_X\".NEXTVAL" })
    {
      Check(!Rejected(text, listed), $"'{text}' names a listed sequence and must pass");
    }

    Check(!Rejected("SEQ_X.NEXTVAL", Listed("SEQ_X")), "an unqualified draw passes when listed unqualified");
    Check(!Rejected("S.SEQ$X.NEXTVAL", Listed("S.SEQ$X")), "a $ in the name is part of it");
    Check(!Rejected("\"S\".\"Seq_X\".NEXTVAL", Listed("S.Seq_X")), "quotes do not change the reference");
  }

  public static void AnotherSchemaOrAnUnlistedSequenceIsRefused()
  {
    var listed = Listed("S.SEQ_X");
    Check(Rejected("OTHER.SEQ_X.NEXTVAL", listed), "the same sequence in another schema must be refused");
    Check(Rejected("SEQ_X.NEXTVAL", listed), "an unqualified draw is not the qualified one the emitter wrote");
    Check(Rejected("S.SEQ_X.NEXTVAL", Listed("SEQ_X")), "a qualified draw is not the unqualified one the emitter wrote");
    Check(Rejected("S.SEQ_Y.NEXTVAL", listed), "an unlisted sequence must be refused");
    Check(Rejected("S.SEQ_X.NEXTVAL", null), "no list means no sequence is accepted");
    Check(Rejected("S.SEQ_X.NEXTVAL", Listed()), "an empty list accepts none");
  }

  public static void AColumnReferenceIsStillRefused()
  {
    var listed = Listed("S.SEQ_X", "A.COL", "COL");
    Check(Rejected("A.COL", listed), "A.COL is an unresolved reference even when it is listed");
    Check(Rejected("S.SEQ_X.CURRVAL", listed), "only NEXTVAL is a sequence draw");
    Check(Rejected("DB.S.SEQ_X.NEXTVAL", listed), "more than a schema qualifier is not a sequence reference");
  }

  public static void AListedSequenceInsideAnExpressionIsAccepted()
  {
    var listed = Listed("S.SEQ_X");
    Check(!Rejected("1000 + S.SEQ_X.NEXTVAL", listed), "a listed draw inside arithmetic must pass");
    Check(Rejected("S.SEQ_X.NEXTVAL + A.COL", listed), "a column beside the draw is still refused");
  }

  private static HashSet<string> Listed(params string[] references) => new(references, StringComparer.OrdinalIgnoreCase);

  private static bool Rejected(string text, IReadOnlySet<string>? sequences)
  {
    var logger = NullLogger.Instance;
    var ctx = new AiFirstProducerDataFlowContext(
      new DagPipeline<Transformation> { Nodes = [], Edges = [] },
      new Dictionary<string, string>(StringComparer.Ordinal),
      new DbtProjectGenerationContext(new RecordingEwiService(), logger),
      new NoOpEtlAssessmentBuilder(),
      logger,
      currentItemName: "probe",
      currentFileName: "producer://SequenceProbe");
    var result = ProducerTargetExpressions.Translate(text, "K", ctx, sequences: sequences);
    return ProducerTargetExpressions.Print(result).Contains(Sentinel, StringComparison.Ordinal);
  }

  private static void Check(bool condition, string message)
  {
    if (!condition)
    {
      throw new InvalidOperationException("SequenceExpressionTests: " + message);
    }
  }
}
