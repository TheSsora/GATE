using System.Diagnostics;
using System.IO;

namespace GATE.Services;

public sealed class StrategyRunner
{
    private Process? _process;

    public bool IsRunning =>
        _process is { HasExited: false };

    public string? CurrentStrategy { get; private set; }

    public async Task StartAsync(string strategyPath)
    {
        if (IsRunning)
            throw new InvalidOperationException(
                "Другая стратегия уже запущена.");

        if (!File.Exists(strategyPath))
            throw new FileNotFoundException(
                "Файл стратегии не найден.",
                strategyPath);

        var startInfo = new ProcessStartInfo
        {
            FileName = "cmd.exe",
            Arguments = $"/c \"\"{strategyPath}\"\"",
            WorkingDirectory = Path.GetDirectoryName(strategyPath)!,
            UseShellExecute = true,
            Verb = "runas"
        };

        _process = Process.Start(startInfo);

        if (_process == null)
            throw new InvalidOperationException(
                "Не удалось запустить стратегию.");

        CurrentStrategy = Path.GetFileName(strategyPath);

        await Task.CompletedTask;
    }
}