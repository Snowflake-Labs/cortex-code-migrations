namespace AiFirst.Producer.Tests;

using System;
using AiFirst.Producer;

internal static class DialectPlatformTests
{
  public static void DeclaredPlatformReplacesOnlyAMisclassifyingExtension()
  {
    (string Extension, string? Declared, string Expected)[] cases =
    [
      // U4: an ODI export is .xml; the declared platform wins.
      ("xml", "odi", "odi"),
      ("xml", "OracleDataIntegrator", "oracledataintegrator"),

      // The extension already names the declared platform: unchanged, so outputs stay byte-identical.
      ("xml", "informatica", "xml"),
      ("xml", "InformaticaPowerCenter", "xml"),
      ("dtsx", "ssis", "dtsx"),
      ("dtsx", "SqlServerIntegrationServices", "dtsx"),

      // No native claim from the extension: the declared platform changes nothing.
      ("json", "adf", "json"),
      ("json", "AzureDataFactory", "json"),
      ("hpl", "hop", "hpl"),
      ("ktr", "pentaho", "ktr"),
      ("yxmd", "alteryx", "yxmd"),

      // Nothing declared: the extension, as before.
      ("xml", null, "xml"),
      ("xml", "", "xml"),
      ("unstated", null, "unstated"),
    ];

    foreach (var (extension, declared, expected) in cases)
    {
      var actual = DialectPlatform.Resolve(extension, declared);
      if (actual != expected)
      {
        throw new InvalidOperationException(
          $"DialectPlatform.Resolve('{extension}', '{declared}') = '{actual}', expected '{expected}'");
      }
    }
  }

  public static void OdiIsNeitherInformaticaNorSsis()
  {
    foreach (var id in new[] { "odi", "oracledataintegrator" })
    {
      if (DialectPlatform.IsInformaticaNative(id) || DialectPlatform.IsSsisNative(id))
      {
        throw new InvalidOperationException($"'{id}' must not classify as a native Informatica/SSIS document");
      }

      if (DialectPlatform.DisplayName(id) != "OracleDataIntegrator")
      {
        throw new InvalidOperationException(
          $"DisplayName('{id}') = '{DialectPlatform.DisplayName(id)}', expected 'OracleDataIntegrator'");
      }
    }

    if (DialectPlatform.DisplayName("xml") != "InformaticaPowerCenter")
    {
      throw new InvalidOperationException("DisplayName('xml') must stay 'InformaticaPowerCenter'");
    }
  }
}
