# Zapret Manager

Простой GUI-менеджер для `zapret-discord-youtube` без запуска `service.bat`.

## Особенности

- Установка/переустановка/удаление сервиса zapret
- Выбор стратегии из доступных .bat файлов
- Управление Game Filter, IPSet, YouTube WS, Auto-Update Check
- Обновление IPSet списка и hosts файла
- Запуск диагностики и тестов
- Очистка кэша Discord
- Замена активных фейков (ACTIVE_DISCORD_UDP.bin, ACTIVE_GAME_UDP.bin)

## Запуск

```bash
python main.py
```

Требуется Windows и Python 3.8+ (tkinter входит в стандартную поставку).

## Структура

```
zapret-manager/
├── main.py       # GUI приложение
├── backend.py    # Логика взаимодействия с системой
├── requirements.txt
└── README.md
```

`zapret-discord-youtube` не изменяется и не модифицируется.
