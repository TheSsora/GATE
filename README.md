# GATE — Zapret Manager + zapret-discord-youtube

**Zapret Manager** — это графический менеджер (Python/Tkinter) для управления обходом DPI/блокировок [zapret-discord-youtube](zapret-discord-youtube) без запуска консольного `service.bat`. Одна кнопка — и служба Windows `zapret` установлена, стратегии и списки обновлены.

> Сам по себе менеджер — оболочка: всю работу выполняет [`zapret-discord-youtube`](zapret-discord-youtube) (бинарники `winws2.exe`, bat-стратегии, IP-списки, lua-скрипты). Поэтому оба проекта идут в комплекте.

## Что умеет Zapret Manager

- 🛠 **Установка / переустановка / удаление службы** Windows `zapret` (через `sc.exe`)
- 📋 **Выбор стратегии обхода** из всех `.bat` файлов (`general.bat`, ALT- и FAKE TLS-варианты) с автоматическим парсингом аргументов `winws2.exe`
- 🎮 **Переключатели**: Game Filter, YouTube WS (режимы fake/disorder), IPSet, Auto-Update Check
- 🔄 **Обновление** ipset-списков и hosts-файла из репозитория, проверка обновлений
- 🔍 **Диагностика и тесты**, очистка кэша Discord, замена активных фейков

## Структура репозитория

```
GATE/
├── zapret-manager/          # GUI-менеджер (main.py + backend.py)
│   └── README.md            # подробная документация менеджера
└── zapret-discord-youtube/  # целевое приложение: bat-стратегии, bin/, lists/, lua/
```

## Запуск

1. Установите Python 3.8+ (tkinter входит в стандартную поставку)
2. Запустите `zapret-manager/zapret-manager.bat` или `python zapret-manager/main.py`
3. Подтвердите запрос прав администратора (UAC) — без них установка службы невозможна

## Как это работает

Менеджер читает bat-стратегии из `zapret-discord-youtube`, извлекает аргументы запуска `winws2.exe`, подставляет настройки (Game Filter, YouTube WS) и регистрирует результат как службу Windows — по той же логике, что и оригинальный `service.bat`, но в удобном GUI.