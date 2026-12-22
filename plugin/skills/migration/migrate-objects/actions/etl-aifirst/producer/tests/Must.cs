namespace AiFirst.Producer.Tests;

using System;
using System.Diagnostics.CodeAnalysis;
using System.Runtime.CompilerServices;

/// <summary>
/// A value a test reads must be present: a null fails the case and names the expression that was
/// null, where the null-forgiving operator would fail later with a bare NullReferenceException.
/// </summary>
internal static class Must
{
  public static T Exist<T>([NotNull] T? value, [CallerArgumentExpression(nameof(value))] string expression = "")
    where T : class =>
    value ?? throw new InvalidOperationException($"expected a value, got null: {expression}");
}
