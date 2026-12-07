
using System.IO;
using System.Text.Json;

namespace GATE.Services;

public sealed class AppSettings
{
    public string? ZapretDirectory { get; set; }

    public static AppSettings Load()
    {
        PortablePaths.EnsureDirectories();

        try
        {
            if (!File.Exists(PortablePaths.SettingsFile))
                return new AppSettings();

            string json = File.ReadAllText(PortablePaths.SettingsFile);

            return JsonSerializer.Deserialize<AppSettings>(json)
                   ?? new AppSettings();
        }
        catch
        {
            return new AppSettings();
        }
    }

    public void Save()
    {
        PortablePaths.EnsureDirectories();

        string json = JsonSerializer.Serialize(
            this,
            new JsonSerializerOptions
            {
                WriteIndented = true
            });

        File.WriteAllText(PortablePaths.SettingsFile, json);
    }
}