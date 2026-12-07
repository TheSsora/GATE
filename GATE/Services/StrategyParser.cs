
using GATE.Models;
using System.IO;
using System.Text;
using System.Text.RegularExpressions;

namespace GATE.Services;

public sealed class StrategyParser
{
    public StrategyCommand Parse(string strategyPath)
    {
        if (!File.Exists(strategyPath))
        {
            throw new FileNotFoundException(
                "Файл стратегии не найден.",
                strategyPath);
        }

        string strategyDirectory =
            Path.GetDirectoryName(strategyPath)!;

        string zapretDirectory =
            Directory.GetParent(strategyDirectory)?.FullName
            ?? throw new InvalidOperationException(
                "Не удалось определить папку Zapret.");

        string binDirectory =
            Path.Combine(zapretDirectory, "bin");

        string executablePath =
            Path.Combine(binDirectory, "winws2.exe");

        var result = new StrategyCommand
        {
            StrategyName =
                Path.GetFileNameWithoutExtension(strategyPath),

            ExecutablePath = executablePath
        };

        if (!File.Exists(executablePath))
        {
            result.Warnings.Add(
                $"Не найден файл: {executablePath}");

            return result;
        }

        string[] lines = File.ReadAllLines(
            strategyPath,
            Encoding.UTF8);

        // Ищем строку запуска winws2.exe.
        int startIndex = Array.FindIndex(
            lines,
            line => line.Contains(
                "start ",
                StringComparison.OrdinalIgnoreCase) &&
                line.Contains(
                    "winws2.exe",
                    StringComparison.OrdinalIgnoreCase));

        if (startIndex < 0)
        {
            result.Warnings.Add(
                "В стратегии не найдена команда запуска winws2.exe.");

            return result;
        }

        // Собираем многострочную команду BAT.
        var command = new StringBuilder();

        for (int i = startIndex; i < lines.Length; i++)
        {
            string line = lines[i].Trim();

            if (string.IsNullOrWhiteSpace(line))
                continue;

            if (i == startIndex)
            {
                // Убираем start "название" /min "%BIN%winws2.exe"
                var match = Regex.Match(
                    line,
                    @"(?i)^start\s+""[^""]*""\s+/min\s+""%BIN%winws2\.exe""\s*(.*)$");

                if (!match.Success)
                {
                    result.Warnings.Add(
                        "Не удалось распознать формат команды start.");

                    return result;
                }

                line = match.Groups[1].Value;
            }

            bool continues = line.EndsWith('^');

            if (continues)
                line = line[..^1].TrimEnd();

            if (command.Length > 0 && line.Length > 0)
                command.Append(' ');

            command.Append(line);

            if (!continues)
                break;
        }

        string arguments = command.ToString();

        // Подставляем пути.
        arguments = arguments.Replace(
            "%BIN%",
            EnsureTrailingSeparator(binDirectory),
            StringComparison.OrdinalIgnoreCase);

        arguments = arguments.Replace(
            "%LISTS%",
            EnsureTrailingSeparator(
                Path.Combine(zapretDirectory, "lists")),
            StringComparison.OrdinalIgnoreCase);

        arguments = arguments.Replace(
            "%LUA%",
            EnsureTrailingSeparator(
                Path.Combine(zapretDirectory, "lua")),
            StringComparison.OrdinalIgnoreCase);

        result.Arguments = arguments;

        // Проверяем переменные, которые пока не обрабатываем.
        if (arguments.Contains("%GameFilterTCP%",
                StringComparison.OrdinalIgnoreCase) ||
            arguments.Contains("%GameFilterUDP%",
                StringComparison.OrdinalIgnoreCase))
        {
            result.Warnings.Add(
                "Не заданы параметры Game Filter.");
        }

        if (arguments.Contains("%YoutubeWSOptions%",
                StringComparison.OrdinalIgnoreCase) ||
            arguments.Contains("%YoutubeWSProfile%",
                StringComparison.OrdinalIgnoreCase))
        {
            result.Warnings.Add(
                "Не заданы параметры YouTube WS.");
        }

        return result;
    }

    private static string EnsureTrailingSeparator(string path)
    {
        return Path.TrimEndingDirectorySeparator(path)
               + Path.DirectorySeparatorChar;
    }
}