using System;
using System.Collections.Generic;
using System.IO;
using System.Text;

namespace GATE.Services
{
    internal class PortablePaths
    {
        public static string AppDirectory => AppContext.BaseDirectory;

        public static string ConfigDirectory =>
            Path.Combine(AppDirectory, "Config");

        public static string LogsDirectory =>
            Path.Combine(AppDirectory, "Logs");

        public static string SettingsFile =>
            Path.Combine(ConfigDirectory, "settings.json");

        public static void EnsureDirectories()
        {
            Directory.CreateDirectory(ConfigDirectory);
            Directory.CreateDirectory(LogsDirectory);
        }
    }
}
