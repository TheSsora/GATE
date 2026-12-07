
using GATE.Models;
using System.IO;

namespace GATE.Services;

public sealed class ZapretScanner
{
    public bool LooksLikeZapret(string? directory)
    {
        if (string.IsNullOrWhiteSpace(directory))
            return false;

        if (!Directory.Exists(directory))
            return false;

        string binPath = Path.Combine(directory, "bin");

        if (!Directory.Exists(binPath))
            return false;

        bool hasWinws = Directory
            .EnumerateFiles(binPath, "winws*.exe")
            .Any();

        bool hasLists = Directory.Exists(
            Path.Combine(directory, "lists"));

        bool hasLua = Directory.Exists(
            Path.Combine(directory, "lua"));

        return hasWinws || hasLists || hasLua;
    }

    public string? FindZapretDirectory()
    {
        string appDirectory = AppContext.BaseDirectory;

        string[] candidates =
        {
            Path.Combine(appDirectory, "Zapret"),
            Path.Combine(appDirectory, "zapret"),
            appDirectory
        };

        return candidates.FirstOrDefault(LooksLikeZapret);
    }

    public IReadOnlyList<StrategyInfo> GetStrategies(string? directory)
    {
        if (!LooksLikeZapret(directory))
            return [];

        var files = Directory
            .EnumerateFiles(directory!, "*.bat", SearchOption.TopDirectoryOnly)
            .Where(file =>
                !Path.GetFileName(file).Equals(
                    "service.bat",
                    StringComparison.OrdinalIgnoreCase))
            .OrderBy(Path.GetFileName);

        return files.Select(file => new StrategyInfo
        {
            Name = Path.GetFileNameWithoutExtension(file)
                .Replace('_', ' ')
                .Replace('-', ' '),

            FileName = Path.GetFileName(file),
            FullPath = file
        }).ToList();
    }
}