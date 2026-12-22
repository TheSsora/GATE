# GATE — zapret-manager

**GATE** — лёгкий GUI-менеджер для [zapret-discord-youtube](https://github.com/TheSsora/zapret-discord-youtube) в стиле VPN-приложений: тёмный интерфейс без рамок Windows, кнопка питания для запуска стратегии и панель инструментов Zapret Tools.

Ядро (bat-стратегии, `winws2.exe`, списки, lua) при первом запуске автоматически скачивается из [релизов форка](https://github.com/TheSsora/zapret-discord-youtube/releases) и устанавливается в `%LOCALAPPDATA%\GATE\core`. Если рядом с репозиторием лежит папка `zapret-discord-youtube` (dev-режим), используется она.

## Особенности

- ⏻ Запуск/остановка выбранной стратегии напрямую (процесс `winws2.exe`, без службы Windows)
- 📋 Выбор стратегии из .bat файлов — выбор сразу переключает активную стратегию
- 🚀 Режим «приложение как служба»: переключатель Run at Startup добавляет GATE в автозагрузку и автоматически поднимает последнюю стратегию при старте Windows
- Управление Game Filter, IPSet, YouTube WS, Auto-Update Check
- Панель Zapret Tools: обновление IPSet списка и hosts файла, проверка версии, диагностика, тесты, очистка кэша Discord, замена активных фейков (ACTIVE_DISCORD_UDP.bin, ACTIVE_GAME_UDP.bin)
- Лог-консоль со всеми событиями
- Сворачивание в трей-режим: кнопка ⬇ в шапке скрывает окно, значок-молния на панели задач возвращает его (кнопка панели задач видна всегда)

## Запуск

```bash
python main.py
```

Требуется Windows и Python 3.8+ (tkinter входит в стандартную поставку). При запуске запрашивает права администратора (UAC) — без них управление процессами работает некорректно.

## Сборка exe

```bash
pip install pyinstaller
python -m PyInstaller --noconfirm --onefile --noconsole --name GATE \
  --icon gate.ico --add-data "gate.ico;." --uac-admin main.py
```

Результат — `dist/GATE.exe` (один файл, ~12 МБ). Пользователю Python не нужен; ядро скачается автоматически при первом запуске.

## Структура

```
zapret-manager/
├── main.py              # GUI приложение
├── backend.py           # Логика взаимодействия с системой
├── gate.ico             # Иконка приложения
├── requirements.txt
└── README.md
```

Установленное ядро изменяется только в runtime-режиме (обновление списков и т.п.); сам GATE его не модифицирует. Логи и служебные файлы хранятся в `%LOCALAPPDATA%\GATE\`.