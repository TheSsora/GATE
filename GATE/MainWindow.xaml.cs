
using System.Collections.ObjectModel;
using System.Windows;
using System.Windows.Media;
using Microsoft.Win32;
using GATE.Models;
using GATE.Services;

namespace GATE;

public partial class MainWindow : Window
{
    private readonly ZapretScanner _scanner = new();
    private readonly StrategyRunner _strategyRunner = new();
    private readonly ZapretServiceManager _serviceManager = new();
    private readonly AppSettings _settings = AppSettings.Load();

    private readonly ObservableCollection<StrategyInfo> _strategies = [];

    public MainWindow()
    {
        InitializeComponent();

        StrategyList.ItemsSource = _strategies;

        // Сначала проверяем сохранённый путь.
        string? path = _settings.ZapretDirectory;

        // Если путь недействителен, ищем Zapret рядом с GATE.exe.
        if (!_scanner.LooksLikeZapret(path))
        {
            path = _scanner.FindZapretDirectory();
        }

        if (!string.IsNullOrWhiteSpace(path))
        {
            SetZapretDirectory(path);
        }
        else
        {
            RefreshView();
        }
    }

    private void SetZapretDirectory(string path)
    {
        _settings.ZapretDirectory = path;

        try
        {
            _settings.Save();
        }
        catch (Exception ex)
        {
            MessageBox.Show(
                $"Не удалось сохранить настройки:\n{ex.Message}",
                "GATE",
                MessageBoxButton.OK,
                MessageBoxImage.Warning);
        }

        RefreshView();
    }

    private void RefreshView()
    {
        string? path = _settings.ZapretDirectory;

        bool valid = _scanner.LooksLikeZapret(path);

        PathBox.Text = valid
            ? path!
            : "Папка не выбрана";

        StatusText.Text = valid
            ? "Компоненты обнаружены"
            : "Компоненты не обнаружены";

        StatusDescription.Text = valid
            ? "Папка Zapret найдена. Доступно сканирование стратегий."
            : "Выберите папку с распакованными компонентами Zapret.";

        StatusDot.Fill = valid
            ? Brushes.MediumSeaGreen
            : Brushes.DarkOrange;

        _strategies.Clear();

        if (valid)
        {
            foreach (var strategy in _scanner.GetStrategies(path))
            {
                _strategies.Add(strategy);
            }
        }

        StrategyCount.Text = _strategies.Count.ToString();

        string serviceStatus = _serviceManager.GetStatus();

        ServiceStatusText.Text = serviceStatus;

        ServiceDescription.Text = serviceStatus switch
        {
            "Запущена" => "Служба Zapret работает.",
            "Остановлена" => "Служба установлена, но остановлена.",
            "Не установлена" => "Служба не найдена в Windows.",
            "Нет доступа" => "Недостаточно прав для проверки.",
            "Запускается" => "Служба запускается.",
            "Останавливается" => "Служба останавливается.",
            "Приостановлена" => "Служба приостановлена.",
            _ => "Состояние службы неизвестно."
        };
    }

    private void ChooseFolder_Click(object sender, RoutedEventArgs e)
    {
        var dialog = new OpenFolderDialog
        {
            Title = "Выберите корневую папку Zapret",
            Multiselect = false
        };

        if (dialog.ShowDialog(this) != true)
            return;

        if (!_scanner.LooksLikeZapret(dialog.FolderName))
        {
            MessageBox.Show(
                "Не удалось распознать структуру Zapret.\n\n" +
                "Убедитесь, что выбрана корневая папка, " +
                "содержащая каталог bin.",
                "Папка не распознана",
                MessageBoxButton.OK,
                MessageBoxImage.Warning);

            return;
        }

        SetZapretDirectory(dialog.FolderName);
    }

    private void Refresh_Click(object sender, RoutedEventArgs e)
    {
        RefreshView();
    }

    private async void StartStrategy_Click(
    object sender,
    RoutedEventArgs e)
    {
        if (sender is not FrameworkElement element ||
            element.Tag is not string strategyPath)
            return;

        try
        {
            await _strategyRunner.StartAsync(strategyPath);

            MessageBox.Show(
                "Команда запуска стратегии передана.",
                "GATE",
                MessageBoxButton.OK,
                MessageBoxImage.Information);
        }
        catch (System.ComponentModel.Win32Exception ex)
        {
            MessageBox.Show(
                $"Запуск отменён или не удался:\n{ex.Message}",
                "GATE",
                MessageBoxButton.OK,
                MessageBoxImage.Warning);
        }
        catch (Exception ex)
        {
            MessageBox.Show(
                $"Ошибка запуска:\n{ex.Message}",
                "GATE",
                MessageBoxButton.OK,
                MessageBoxImage.Error);
        }
    }

    private async Task ExecuteServiceActionAsync(
    Func<Task> action,
    string successMessage)
    {
        try
        {
            await action();

            RefreshView();

            MessageBox.Show(
                successMessage,
                "GATE",
                MessageBoxButton.OK,
                MessageBoxImage.Information);
        }
        catch (Exception ex)
        {
            RefreshView();

            MessageBox.Show(
                $"Не удалось выполнить операцию:\n\n{ex.Message}",
                "Ошибка службы",
                MessageBoxButton.OK,
                MessageBoxImage.Error);
        }
    }

    private async void StartService_Click(
        object sender,
        RoutedEventArgs e)
    {
        await ExecuteServiceActionAsync(
            _serviceManager.StartAsync,
            "Служба Zapret запущена.");
    }

    private async void StopService_Click(
        object sender,
        RoutedEventArgs e)
    {
        var result = MessageBox.Show(
            "Вы действительно хотите остановить службу Zapret?",
            "Остановка службы",
            MessageBoxButton.YesNo,
            MessageBoxImage.Question);

        if (result != MessageBoxResult.Yes)
            return;

        await ExecuteServiceActionAsync(
            _serviceManager.StopAsync,
            "Служба Zapret остановлена.");
    }

    private async void RestartService_Click(
        object sender,
        RoutedEventArgs e)
    {
        var result = MessageBox.Show(
            "Перезапустить службу Zapret?",
            "Перезапуск службы",
            MessageBoxButton.YesNo,
            MessageBoxImage.Question);

        if (result != MessageBoxResult.Yes)
            return;

        await ExecuteServiceActionAsync(
            _serviceManager.RestartAsync,
            "Служба Zapret перезапущена.");
    }
    private async void InstallService_Click(
    object sender,
    RoutedEventArgs e)
    {
        string? path = _settings.ZapretDirectory;

        if (!_scanner.LooksLikeZapret(path))
        {
            MessageBox.Show(
                "Папка Zapret не найдена.",
                "GATE",
                MessageBoxButton.OK,
                MessageBoxImage.Warning);

            return;
        }

        var result = MessageBox.Show(
            "Будет запущен оригинальный установщик Zapret.\n\n" +
            "Он запросит права администратора и предложит выбрать стратегию.\n\n" +
            "Продолжить?",
            "Установка службы",
            MessageBoxButton.YesNo,
            MessageBoxImage.Question);

        if (result != MessageBoxResult.Yes)
            return;

        try
        {
            await _serviceManager.InstallAsync(path);

            RefreshView();

            MessageBox.Show(
                "Служба Zapret успешно обнаружена в Windows.",
                "GATE",
                MessageBoxButton.OK,
                MessageBoxImage.Information);
        }
        catch (System.ComponentModel.Win32Exception ex)
            when (ex.NativeErrorCode == 1223)
        {
            MessageBox.Show(
                "Запрос прав администратора был отменён.",
                "GATE",
                MessageBoxButton.OK,
                MessageBoxImage.Warning);
        }
        catch (Exception ex)
        {
            MessageBox.Show(
                $"Ошибка установки:\n\n{ex.Message}",
                "GATE",
                MessageBoxButton.OK,
                MessageBoxImage.Error);
        }

        RefreshView();
    }
}