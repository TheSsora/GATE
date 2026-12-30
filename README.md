# Zapret UI

**Zapret UI** — это лёгкий GUI-менеджер (Python/Tkinter) в стиле VPN-приложений для управления обходом DPI/блокировок [zapret](https://github.com/bol-van/zapret) (Discord, YouTube и др.). Одна кнопка питания — и выбранная стратегия запущена; при следующем входе Windows она поднимется автоматически.

> Zapret UI — оболочка: всю работу выполняет ядро [zapret-discord-youtube](https://github.com/TheSsora/zapret-discord-youtube) — форк оригинала от [Flowseal](https://github.com/Flowseal/zapret-discord-youtube): бинарник `winws2.exe`, bat-стратегии, IP-списки, lua-скрипты. Ядро **не хранится в этом репозитории** — оно автоматически скачивается при первом запуске из [релизов форка](https://github.com/TheSsora/zapret-discord-youtube/releases) и устанавливается в `%LOCALAPPDATA%\ZapretUI\core`.

## Установка и запуск

1. Скачайте **`ZapretUI.exe`** (сборка PyInstaller, один файл, ~12 МБ) из [релизов](https://github.com/TheSsora/ZapretUI/releases/latest) и запустите его
2. При первом запуске подтвердите запрос прав администратора (UAC) — по дизайн-требованию, без них управление процессами обхода работает некорректно
3. Мастер установки скачает ядро `gate-core.zip` из последнего релиза [форка](https://github.com/TheSsora/zapret-discord-youtube/releases) и распакует его в `%LOCALAPPDATA%\ZapretUI\core` (нужен интернет при первом запуске)

**Требования:** Windows 10/11, права администратора, интернет при первом запуске. Python устанавливать не нужно — всё в одном exe.

## Что умеет Zapret UI

### Стратегия и запуск
- ⏻ **Кнопка питания** — запуск / остановка выбранной стратегии напрямую (процесс `winws2.exe`, без службы Windows); пульсирующая индикация состояния running/pending/stopped
- 📋 **Выбор стратегии** из всех `.bat` файлов (`general.bat`, ALT- и FAKE TLS-варианты) — выбор сразу переключает активную стратегию, текущая подсвечена в списке
- 🚀 **«Service» = само приложение**: переключатель *Run at Startup* добавляет приложение в автозагрузку — при старте Windows автоматически поднимается последняя активная стратегия

### Настройки
- 🎮 **Game Filter** — вкл/выкл с выбором режима и портов
- ▶️ **YouTube WS** — режимы fake / disorder
- 🔄 **Auto-Update Check** — автопроверка обновлений
- 🧩 **Toggle IPSet** — быстрое переключение ipset-режима

### Панель инструментов (Zapret Tools)
Отдельная панель, закреплённая вплотную к правому краю главного окна:
- **Updates**: обновление ipset-списков и hosts-файла из репозитория, проверка версии
- **Utilities**: диагностика, тесты, очистка кэша Discord, замена активных фейков
- **Console**: лог-панель со всеми событиями (зелёный `[OK]` / красный `[ERROR]`) и кнопкой очистки

### Окно и панель задач
- ⬇ **Кнопка сворачивания** в шапке — приложение скрывается и возвращается через кнопку на панели задач (значок-молния), кнопка на панели задач видна всегда
- Приложение запросит UAC при каждом запуске; ядро и логи хранятся в `%LOCALAPPDATA%\ZapretUI\`

## Интерфейс

Тёмная минималистичная тема без рамок Windows: оба окна — единое целое (главное 410×580 + панель Tools 320 px), перетаскивание за шапку, кастомные кнопки закрытия ✕, плавная привязка панели к главному окну при перемещении.

## Структура репозитория

```
GATE/
└── zapret-manager/          # исходники GUI-менеджера
    ├── main.py              # GUI (Tkinter) + логика elevation
    ├── backend.py           # работа с ядром, стратегиями, автозагрузкой
    ├── ZapretUI.spec        # сборочный конфиг PyInstaller
    ├── gate.ico             # иконка приложения (молния)
    └── README.md            # документация менеджера
```

Ядро `zapret-discord-youtube` поставляется отдельным архивом в релизах [форка](https://github.com/TheSsora/zapret-discord-youtube).

## Сборка из исходников

```bash
pip install pyinstaller
cd zapret-manager
python -m PyInstaller --noconfirm ZapretUI.spec
```

Готовый файл появится в `zapret-manager/dist/ZapretUI.exe`. Для запуска из исходников (dev-режим) достаточно `python main.py` — если рядом лежит папка `zapret-discord-youtube`, приоритет у неё.

## Обновление приложения

Zapret UI умеет обновлять сам себя: кнопка **Update App** (окно Tools → Updates) сравнивает версию в `backend.py` (`APP_VERSION`) с последним релизом [TheSsora/ZapretUI](https://github.com/TheSsora/ZapretUI/releases), скачивает новый `ZapretUI.exe`, подменяет текущий файл и предлагает перезапуск. Старый exe сохраняется как `*.exe.old` и удаляется при следующем запуске.

> ⚠️ При каждом новом релизе нужно: 1) увеличить `APP_VERSION` в `backend.py`, 2) пересобрать `ZapretUI.exe` (`python -m PyInstaller --noconfirm ZapretUI.spec`), 3) опубликовать релиз с тегом `vX.Y.Z` и ассетом `ZapretUI.exe`.

## Upstream и благодарности

- [zapret](https://github.com/bol-van/zapret) — сам движок обхода DPI (автор bol-van)
- [zapret-discord-youtube](https://github.com/Flowseal/zapret-discord-youtube) — **основное ядро-оригинал** разработки (автор Flowseal): стратегии, конфиги и скрипты, на которых основан наш форк [TheSsora/zapret-discord-youtube](https://github.com/TheSsora/zapret-discord-youtube)

Проект Zapret UI использует ядро из форка; вся разработка ядра принадлежит его оригинальным авторам.

## Как это работает

При первом запуске Zapret UI скачивает `gate-core.zip` из последнего релиза [форка zapret-discord-youtube](https://github.com/TheSsora/zapret-discord-youtube) и распаковывает его в `%LOCALAPPDATA%\ZapretUI\core`. Далее приложение читает bat-стратегии, извлекает аргументы запуска `winws2.exe`, подставляет текущие настройки (Game Filter, YouTube WS) и запускает процесс напрямую — по той же логике, что и оригинальный `service.bat`, но без установки службы. Роль «службы» выполняет само приложение в автозагрузке: оно стартует с Windows и автоматически возобновляет последнюю использованную стратегию.