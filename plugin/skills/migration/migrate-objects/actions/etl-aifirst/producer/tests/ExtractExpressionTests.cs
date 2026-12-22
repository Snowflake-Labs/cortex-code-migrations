namespace AiFirst.Producer.Tests;

using System;
using System.Collections.Generic;
using AiFirst.Producer;
using Microsoft.Extensions.Logging.Abstractions;
using Snowflake.SnowConvert.EtlToDbt.Dag;
using Snowflake.SnowConvert.EtlToDbt.DbtGeneration;
using Snowflake.SnowConvert.EtlToDbt.Models;

/// <summary>
/// A listed EXTRACT is identical only for the fields platform_odi.json documents (YEAR, MONTH, DAY);
/// any other field goes to repair.
/// </summary>
internal static class ExtractExpressionTests
{
  private const string Sentinel = "__PRODUCER_EXPRESSION" + "_NOT_CONVERTED__";

  public static void ADocumentedFieldPassesThrough()
  {
    foreach (var text in new[] { "EXTRACT(YEAR FROM HIRE_DATE)", "EXTRACT(MONTH FROM HIRE_DATE)", "extract(day from HIRE_DATE)" })
    {
      Check(!Rejected(text), $"'{text}' extracts a documented field and must pass");
    }
  }

  public static void AnotherFieldIsRefused()
  {
    foreach (var text in new[]
    {
      "EXTRACT(TIMEZONE_ABBR FROM CURRENT_TIMESTAMP)", "EXTRACT(TIMEZONE_REGION FROM CURRENT_TIMESTAMP)",
      "EXTRACT(HOUR FROM HIRE_DATE)", "EXTRACT(YEAR FROM HIRE_DATE) + EXTRACT(SECOND FROM HIRE_DATE)",
    })
    {
      Check(Rejected(text), $"'{text}' extracts an undocumented field and must be refused");
    }
  }

  private static bool Rejected(string text)
  {
    var logger = NullLogger.Instance;
    var ctx = new AiFirstProducerDataFlowContext(
      new DagPipeline<Transformation> { Nodes = [], Edges = [] },
      new Dictionary<string, string>(StringComparer.Ordinal),
      new DbtProjectGenerationContext(new RecordingEwiService(), logger),
      new NoOpEtlAssessmentBuilder(),
      logger,
      currentItemName: "probe",
      currentFileName: "producer://ExtractProbe");
    var known = new HashSet<string>(StringComparer.OrdinalIgnoreCase) { "EXTRACT" };
    var result = ProducerTargetExpressions.Translate(text, "K", ctx, known);
    return ProducerTargetExpressions.Print(result).Contains(Sentinel, StringComparison.Ordinal);
  }

  private static void Check(bool condition, string message)
  {
    if (!condition)
    {
      throw new InvalidOperationException("ExtractExpressionTests: " + message);
    }
  }
}
