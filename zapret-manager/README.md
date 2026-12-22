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