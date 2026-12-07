using System.IO;

namespace GATE.Models;

public sealed class StrategyCommand
{
    public string StrategyName { get; set; } = "";

    public string ExecutablePath { get; set; } = "";

    // Аргументы после winws2.exe.
    // Пока могут содержать неподставленные переменные.
    public string Arguments { get; set; } = "";

    public List<string> Warnings { get; set; } = [];

    public bool IsValid =>
    File.Exists(ExecutablePath) &&
    !Arguments.Contains('%');
}