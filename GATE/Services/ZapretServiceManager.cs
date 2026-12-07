using System.ServiceProcess;
using System.Diagnostics;
using System.IO;

namespace GATE.Services;

public sealed class ZapretServiceManager
{
    private const string ServiceName = "zapret";

    private static readonly TimeSpan Timeout =
        TimeSpan.FromSeconds(20);

    // Проверка наличия службы
    public bool Exists()
    {
        return ServiceController
            .GetServices()
            .Any(service =>
                service.ServiceName.Equals(
                    ServiceName,
                    StringComparison.OrdinalIgnoreCase));
    }

    // Получение текущего состояния
    public string GetStatus()
    {
        try
        {
            using var service = new ServiceController(ServiceName);

            return GetStatusText(service.Status);
        }
        catch (InvalidOperationException)
        {
            return "Не установлена";
        }
        catch (System.ComponentModel.Win32Exception)
        {
            return "Нет доступа";
        }
    }

    // Запуск службы
    public Task StartAsync()
    {
        return Task.Run(() =>
        {
            using var service = new ServiceController(ServiceName);

            service.Refresh();

            if (service.Status == ServiceControllerStatus.Running)
                return;

            if (service.Status == ServiceControllerStatus.Stopped)
            {
                service.Start();
            }
            else if (service.Status == ServiceControllerStatus.StopPending)
            {
                service.WaitForStatus(
                    ServiceControllerStatus.Stopped,
                    Timeout);

                service.Start();
            }

            service.WaitForStatus(
                ServiceControllerStatus.Running,
                Timeout);
        });
    }

    // Остановка службы
    public Task StopAsync()
    {
        return Task.Run(() =>
        {
            using var service = new ServiceController(ServiceName);

            service.Refresh();

            if (service.Status == ServiceControllerStatus.Stopped)
                return;

            if (service.Status == ServiceControllerStatus.Running)
            {
                service.Stop();
            }

            service.WaitForStatus(
                ServiceControllerStatus.Stopped,
                Timeout);
        });
    }

    // Перезапуск службы
    public async Task RestartAsync()
    {
        await StopAsync();
        await StartAsync();
    }

    private static string GetStatusText(
        ServiceControllerStatus status)
    {
        return status switch
        {
            ServiceControllerStatus.Running => "Запущена",
            ServiceControllerStatus.Stopped => "Остановлена",
            ServiceControllerStatus.StartPending => "Запускается",
            ServiceControllerStatus.StopPending => "Останавливается",
            ServiceControllerStatus.Paused => "Приостановлена",
            _ => "Неизвестно"
        };
    }
    // Запуск оригинального установщика Zapret
    public async Task InstallAsync(string zapretDirectory)
    {
        string serviceBat = Path.Combine(
            zapretDirectory,
            "service.bat");

        if (!File.Exists(serviceBat))
        {
            throw new FileNotFoundException(
                "Файл service.bat не найден.",
                serviceBat);
        }

        var startInfo = new ProcessStartInfo
        {
            FileName = "cmd.exe",
            Arguments = $"/c \"\"{serviceBat}\"\"",
            WorkingDirectory = zapretDirectory,
            UseShellExecute = true,
            Verb = "runas"
        };

        using var process = Process.Start(startInfo);

        if (process == null)
        {
            throw new InvalidOperationException(
                "Не удалось запустить установщик Zapret.");
        }

        await process.WaitForExitAsync();

        if (!Exists())
        {
            throw new InvalidOperationException(
                $"Служба Zapret не обнаружена после установки.\n" +
                $"Код завершения установщика: {process.ExitCode}");
        }
    }
}