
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
}