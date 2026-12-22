namespace AiFirst.Producer.Tests;

using System;
using System.IO;
using System.Linq;
using AiFirst.Producer;
using Microsoft.Extensions.Logging.Abstractions;
using Snowflake.SnowConvert.EtlToDbt.Dbt;
using Snowflake.SnowConvert.EtlToDbt.DbtGeneration;
using Snowflake.SnowConvert.EtlToDbt.FileSystem;
using Snowflake.SnowConvert.EtlToDbt.Serialization;
using Snowflake.SnowConvert.EtlToDbt.Services;
using Snowflake.SnowConvert.EtlToDbt.Utils;
using Snowflake.SnowConvert.EtlToDbt.Variables;

internal static class ProducerParametersTests
{
  /// <summary>
  /// Pins the render-style mapping: a VARCHAR value is double-quoted so YAML keeps it a string, any
  /// other type uses the engine default so an ISO date or a number is not forced into a string.
  /// The match on the type name is case-insensitive.
  /// </summary>
  public static void VarcharIsDoubleQuotedOtherTypesUseDefault()
  {
    var definitions = ProducerParameters.Build(
      "unit",
      new[]
      {
        ("S", "abc", "VARCHAR", false),
        ("L", "x", "varchar", false),
        ("D", "2024-01-01", "DATE", false),
        ("N", "10", "NUMBER", true),
      });

    var expected = new[]
    {
      EtlVariableValueRenderStyle.DoubleQuoted,
      EtlVariableValueRenderStyle.DoubleQuoted,
      EtlVariableValueRenderStyle.Default,
      EtlVariableValueRenderStyle.Default,
    };
    Assert(definitions.Count == expected.Length, "expected one definition per value");
    var actual = definitions.Select(d => d.ValueRenderStyle).ToArray();
    for (var i = 0; i < expected.Length; i++)
    {
      Assert(actual[i] == expected[i],
        $"{definitions[i].Name} ({definitions[i].DataType}): expected {expected[i]}, got {actual[i]}");
    }
  }

  /// <summary>
  /// Pins what the engine renders for those definitions in the generated dbt_project.yml vars, so a
  /// change in the engine's YAML rendering fails here and not in generated projects.
  /// </summary>
  public static void RenderedDbtVarsKeepVarcharQuotedAndOthersUnquoted()
  {
    var definitions = ProducerParameters.Build(
      "unit",
      new[]
      {
        ("S", "abc", "VARCHAR", false),
        ("D", "2024-01-01", "DATE", false),
        ("NUM", "10", "NUMBER", true),
      });
    var dir = Path.Combine(Path.GetTempPath(), "producer-params-" + Guid.NewGuid().ToString("N"));
    Directory.CreateDirectory(dir);
    try
    {
      var fileSystem = new FileSystemService();
      var yaml = new YamlSerializer();
      var logger = NullLogger.Instance;
      new DbtProjectStructureWriter(
        fileSystem, yaml, new DbtPackageTracker(), new DbtProfileSpecWriter(fileSystem, yaml, logger), logger)
        .InitializeProjectStructure(dir, definitions, ProducerParameters.EmptyContents());
      var text = File.ReadAllText(Path.Combine(dir, "dbt_project.yml"));
      var lines = text.Split('\n').Select(l => l.TrimEnd('\r')).ToArray();
      Assert(lines.Contains("  S: \"abc\""), "VARCHAR default must render double-quoted in the dbt vars:\n" + text);
      Assert(lines.Contains("  D: 2024-01-01"), "DATE default must render unquoted in the dbt vars:\n" + text);
      Assert(lines.Contains("  NUM: 10"), "NUMBER default must render unquoted in the dbt vars:\n" + text);
    }
    finally
    {
      Directory.Delete(dir, true);
    }
  }

  private static void Assert(bool condition, string message)
  {
    if (!condition)
    {
      throw new InvalidOperationException("ProducerParameters: " + message);
    }
  }
}
