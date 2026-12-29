# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""ru interface strings for SolidWriting."""

from __future__ import annotations

STRINGS: dict[str, str] = {
    "1 app allowed.": "Разрешено приложений: 1.",
    "1 personal template": "1 личный шаблон",
    "1 recovery draft ready.": "1 черновик восстановления готов.",
    "1 saved approval.": "Сохранено одобрение: 1.",
    "A local word-break table derived from the public-domain Moby Hyphenator II word list.": (
        "Локальная таблица переносов, основанная на общедоступном списке слов Moby Hyphenator II."
    ),
    "A3": "A3",
    "A4": "A4",
    "A5": "A5",
    "About": "О программе",
    "About SolidWriting": "О SolidWriting",
    "Accept messages from the Meshranium relay on your network. Off by default.": (
        "Принимать сообщения от ретранслятора Meshranium в вашей сети. По умолчанию выключено."
    ),
    "Active, {clock} left (127.0.0.1 only)": "Активно, осталось {clock} (только 127.0.0.1)",
    "Add": "Добавить",
    "Add a bookmark for the current selection": "Добавить закладку для текущего выделения",
    "Add bookmark": "Добавить закладку",
    "Add word...": "Добавить слово...",
    "Adjust control spacing and typography on mobile screens.": (
        "Настройка отступов и шрифта на мобильных экранах."
    ),
    "All": "Все",
    "All documents": "Все документы",
    "All pages": "Все страницы",
    "Allow 127.0.0.1 relay routing for 5 minutes.": (
        "Разрешить маршрутизацию через 127.0.0.1 на 5 минут."
    ),
    "Allow LAN relay peers": "Разрешить одноранговые узлы ретрансляции в локальной сети",
    (
        "Allow an AI assistant to run SolidWriting tools from a terminal or MCP client. Off"
        " "
        "by default."
    ): (
        "Разрешить ИИ-помощнику запускать инструменты SolidWriting из терминала или клиента"
        " "
        "MCP. По умолчанию выключено."
    ),
    (
        "Allow local scripts to ask the open window for basic document info over a private "
        "local channel. Off by default."
    ): (
        "Разрешить локальным скриптам запрашивать у открытого окна базовые сведения о "
        "документе по частному локальному каналу. По умолчанию выключено."
    ),
    "Allowed Apps": "Разрешённые приложения",
    "Always": "Всегда",
    "Animate panels, transitions, and editing feedback.": (
        "Анимировать панели, переходы и отклик редактирования."
    ),
    "Animate zoom changes and caret motion.": "Анимация изменения масштаба и движения курсора.",
    "Animate zoom changes on the canvas.": "Анимировать изменение масштаба на холсте.",
    "Animation effects": "Эффекты анимации",
    "Apache 2.0": "Apache 2.0",
    "Applied.": "Применено.",
    "Apply": "Применить",
    (
        "Approving a transfer saves it for that app and document or folder. Select a saved "
        "approval to revoke it."
    ): (
        "Одобрение передачи сохраняет её для этого приложения и документа или папки. "
        "Выберите сохранённое одобрение, чтобы отозвать его."
    ),
    "Apps are blocked until you allow them here. Changes save immediately.": (
        "Приложения блокируются, пока вы не разрешите их здесь. Изменения сохраняются сразу."
    ),
    "Ask before opening documents or images sent over IPC.": (
        "Спрашивать перед открытием документов или изображений, полученных через IPC."
    ),
    "Ask for approval again the next time this app sends content.": (
        "Снова запрашивать одобрение при следующей отправке содержимого этим приложением."
    ),
    "Author": "Автор",
    "Author initials": "Инициалы автора",
    "Author name": "Имя автора",
    "Auto": "Авто",
    "Auto uses the document page orientation.": (
        "«Авто» использует ориентацию страницы документа."
    ),
    "AutoCorrect": "Автозамена",
    "AutoRecovery drafts": "Черновики автосохранения",
    "AutoRecovery saves unsaved edits every minute.": (
        "Автосохранение сохраняет несохранённые правки каждую минуту."
    ),
    "AutoSave": "Автосохранение",
    "Automatic hyphenation": "Автоматические переносы",
    "Automatically save changes to the current file": (
        "Автоматически сохранять изменения в текущем файле"
    ),
    "Back": "Назад",
    "Back to Document": "Вернуться к документу",
    "Back to document": "Вернуться к документу",
    "Blank": "Пустой",
    "Blank Document": "Пустой документ",
    "Blink the insertion caret.": "Мигание курсора ввода.",
    "Bold": "Полужирный",
    "Bookmarks": "Закладки",
    "Browse": "Обзор",
    "Browse all {count} templates": "Просмотреть все шаблоны ({count})",
    "Browse for a document": "Выбрать документ",
    "Browse this device for a document": "Выбрать документ на этом устройстве",
    "Browse…": "Обзор…",
    "Built-in templates": "Встроенные шаблоны",
    "Bundled fonts": "Встроенные шрифты",
    "Bundled fonts and licenses": "Встроенные шрифты и лицензии",
    "Business Letter": "Деловое письмо",
    "CLI": "CLI",
    "CLI & MCP": "CLI и MCP",
    "Cancel": "Отмена",
    "Caret animation": "Анимация курсора",
    "Characters": "Символы",
    "Characters (no spaces)": "Символы (без пробелов)",
    "Characters (with spaces)": "Символы (с пробелами)",
    "Check Relay": "Проверить ретранслятор",
    "Check that Meshranium Connect is listening on 127.0.0.1:{port}.": (
        "Проверьте, что Meshranium Connect прослушивает 127.0.0.1:{port}."
    ),
    "Checking the local relay...": "Проверка локального ретранслятора...",
    "Checking...": "Проверка...",
    "Choose a folder in Options to add personal templates.": (
        "Выберите папку в параметрах, чтобы добавить личные шаблоны."
    ),
    "Choose one-sided or two-sided printing.": (
        "Выберите одностороннюю или двустороннюю печать."
    ),
    "Clear": "Очистить",
    "Clear Activity": "Очистить журнал",
    "Clear unpinned recent documents": "Очистить незакреплённые недавние документы",
    "Clear unpinned recent documents. Files are not deleted.": (
        "Очистить незакреплённые недавние документы. Файлы не удаляются."
    ),
    "Clipboard": "Буфер обмена",
    "Close": "Закрыть",
    "Close current document": "Закрыть текущий документ",
    "Close navigator": "Закрыть навигатор",
    "Close the current document": "Закрыть текущий документ",
    "Collapse section": "Свернуть раздел",
    "Collate": "Разобрать по копиям",
    "Collate is available when printing more than one copy.": (
        "Разбивка по копиям доступна при печати более одной копии."
    ),
    "Colours for the whole app.": "Цвета для всего приложения.",
    "Comments": "Примечания",
    "Community": "Сообщество",
    "Compact": "Компактная",
    "Confirm external files": "Подтверждать внешние файлы",
    (
        "Connect an AI assistant or a local script to SolidWriting. Both controls above are"
        " "
        "off by default. Live tools such as live_status and live_read act on the document "
        "open in this window."
    ): (
        "Подключите ИИ-помощника или локальный скрипт к SolidWriting. Обе настройки выше по"
        " "
        "умолчанию выключены. Инструменты вроде live_status и live_read работают с "
        "документом, открытым в этом окне."
    ),
    "Connection": "Подключение",
    "Connection works. SolidWriting answered in {ms} ms.": (
        "Подключение работает. SolidWriting ответил за {ms} мс."
    ),
    "Content preview": "Предпросмотр содержимого",
    "Continue Without Restoring": "Продолжить без восстановления",
    (
        "Contributions are welcome through the project repository and issue tracker. The "
        "project follows the Contributor Covenant Code of Conduct, version 2.1."
    ): (
        "Мы приветствуем вклад через репозиторий проекта и систему отслеживания вопросов. "
        "Проект следует Кодексу поведения Contributor Covenant версии 2.1."
    ),
    "Contributors": "Участники",
    "Copied!": "Скопировано!",
    "Copies": "Копии",
    "Copy": "Копировать",
    "Copy MCP Config": "Копировать конфигурацию MCP",
    "Copy Prompt Guide": "Копировать руководство по промптам",
    (
        "Copy this block into your MCP client's server settings. It starts the stdio tools "
        "in this installation."
    ): (
        "Скопируйте этот блок в настройки сервера вашего клиента MCP. Он запускает "
        "инструменты stdio из этой установки."
    ),
    "Could not create folder: {error}": "Не удалось создать папку: {error}",
    "Could not open folder: {path}": "Не удалось открыть папку: {path}",
    "Could not open template: {name}": "Не удалось открыть шаблон: {name}",
    "Could not open {name}.": "Не удалось открыть {name}.",
    "Could not open {name}: {error}": "Не удалось открыть {name}: {error}",
    (
        "Could not reach the local relay. Check that Meshranium Connect is running, then "
        "try again."
    ): (
        "Не удалось связаться с локальным ретранслятором. Проверьте, запущен ли Meshranium "
        "Connect, и повторите попытку."
    ),
    "Could not start the local service: {detail}": (
        "Не удалось запустить локальную службу: {detail}"
    ),
    "Cream": "Кремовый",
    "Create Folder": "Создать папку",
    "Create a document from a template": "Создать документ из шаблона",
    "Current page": "Текущая страница",
    "Current page is not available.": "Текущая страница недоступна.",
    "Custom dictionary words": "Пользовательские слова словаря",
    "Custom range": "Произвольный диапазон",
    "Custom range: page numbers or ranges such as 1, 3-5.": (
        "Произвольный диапазон: номера страниц или диапазоны, например 1, 3-5."
    ),
    "Cut": "Вырезать",
    "DOCM (OOXML, macros)": "DOCM (OOXML, макросы)",
    "DOCX (OOXML)": "DOCX (документ OOXML)",
    "Dark Mode": "Тёмный режим",
    "Dark Page": "Тёмная страница",
    "Dark page": "Тёмная страница",
    "Dark paper for uncolored pages.": "Тёмная бумага для страниц без цвета.",
    "Default page size": "Размер страницы по умолчанию",
    "Default save format": "Формат сохранения по умолчанию",
    "Delete": "Удалить",
    "Delete Local Copy": "Удалить локальную копию",
    "Delete bookmark": "Удалить закладку",
    "Delete selected bookmark": "Удалить выбранную закладку",
    "Delete the selected local recovery copy?\nYour original files are unaffected.": (
        "Удалить выбранную локальную копию восстановления?\nИсходные файлы не затрагиваются."
    ),
    "Description": "Описание",
    "Design": "Конструктор",
    "Desktop and mobile word processor.": "Текстовый процессор для ПК и мобильных устройств.",
    (
        "Deterministic pure-Python layout and pagination with font metrics read from Qt and"
        " "
        "bundled fonts."
    ): (
        "Детерминированная вёрстка и разбиение на страницы на чистом Python с метриками "
        "шрифтов из Qt и встроенных шрифтов."
    ),
    "Developer": "Разработчик",
    "Device storage": "Память устройства",
    "Dictionaries folder": "Папка словарей",
    "Dictionary": "Словарь",
    "Dictionary used for spelling checks.": "Словарь для проверки правописания.",
    "Direct formatting on this text": "Прямое форматирование этого текста",
    "Dismiss": "Закрыть",
    "Display": "Отображение",
    "Distance covered by one wheel notch.": "Расстояние за одно деление колеса мыши.",
    "Document Info": "Сведения о документе",
    "Document statistics": "Статистика документа",
    (
        "Documents are processed locally on this device. SolidWriting has zero telemetry "
        "and makes no automatic network requests. Recovery drafts stay encrypted on your "
        "device, and the application source is Apache-2.0 licensed."
    ): (
        "Документы обрабатываются локально на этом устройстве. SolidWriting не собирает "
        "телеметрию и не выполняет автоматических сетевых запросов. Черновики "
        "восстановления остаются зашифрованными на вашем устройстве, а исходный код "
        "приложения распространяется по лицензии Apache-2.0."
    ),
    "Done": "Готово",
    "Draft": "Черновик",
    "Draw": "Рисование",
    (
        "Each shipped locale carries a complete catalog for the shared interface keys "
        "({keys} keys in English). Right-to-left interface locales are not shipped in this "
        "release."
    ): (
        "Каждая поставляемая локаль содержит полный каталог общих ключей интерфейса ({keys}"
        " "
        "ключей на английском). Локали интерфейса с письмом справа налево в этот выпуск не "
        "входят."
    ),
    "Editable OpenDocument text file for ODF and other ODF editors.": (
        "Редактируемый текстовый файл OpenDocument для ODF и других редакторов ODF."
    ),
    "Editable OOXML document for sharing and further editing.": (
        "Редактируемый документ OOXML для обмена и дальнейшего редактирования."
    ),
    "Editing": "Редактирование",
    "Enable for 5 Minutes": "Включить на 5 минут",
    "End the relay session immediately.": "Немедленно завершить сеанс ретрансляции.",
    "English": "Английский",
    "English is the fallback for any untranslated interface string.": (
        "Английский используется как запасной для любой непереведённой строки интерфейса."
    ),
    "Equation Tools": "Средства для работы с формулами",
    "Even pages": "Чётные страницы",
    "Expand section": "Развернуть раздел",
    "Export": "Экспорт",
    "Export Diagnostics": "Экспорт диагностики",
    "Export Diagnostics...": "Экспорт диагностики...",
    "Export Document": "Экспортировать документ",
    "Export a copy of the document": "Экспортировать копию документа",
    "FODT (Flat XML)": "FODT (плоский XML)",
    "Fast": "Быстро",
    "File": "Файл",
    "File / Batch": "Файл / Пакет",
    "File details": "Сведения о файле",
    "File not found": "Файл не найден",
    "Filter headings": "Фильтр заголовков",
    "Filter headings…": "Фильтр заголовков…",
    "Fit": "По размеру",
    "Fit page to preview width": "Уместить страницу по ширине предпросмотра",
    "Fit to page": "По размеру страницы",
    "Fit to width": "По ширине",
    "Fix smart punctuation and capitals while you type.": (
        "Исправлять умную пунктуацию и регистр при вводе."
    ),
    "Fixed-layout PDF for printing, sharing and archiving.": (
        "PDF с фиксированной вёрсткой для печати, обмена и архивации."
    ),
    "Flat OpenDocument (.fodt)": "Плоский OpenDocument (.fodt)",
    "Focus View": "Режим фокуса",
    "Folder not created yet": "Папка ещё не создана",
    "Font": "Шрифт",
    "Footnotes": "Сноски",
    "Format": "Формат",
    "Format Painter": "Формат по образцу",
    "Format Picture": "Формат рисунка",
    "Format Shape": "Формат фигуры",
    "Format suggested in Save As.": "Формат, предлагаемый в окне «Сохранить как».",
    "Formatting Marks": "Знаки форматирования",
    (
        "Full license and third-party notice files ship with SolidWriting as LICENSE, "
        "NOTICE, THIRD_PARTY_NOTICES.md, COPYING and COPYING.LESSER."
    ): (
        "Полные файлы лицензии и уведомлений о сторонних компонентах поставляются с "
        "SolidWriting: LICENSE, NOTICE, THIRD_PARTY_NOTICES.md, COPYING и COPYING.LESSER."
    ),
    "Full ribbon or a compact command bar.": "Полная лента или компактная панель команд.",
    "General": "Общие",
    "GitHub": "GitHub",
    "Glide the caret between edits.": "Плавное перемещение курсора между правками.",
    "Good afternoon": "Добрый день",
    "Good evening": "Добрый вечер",
    "Good morning": "Доброе утро",
    "Got it": "Понятно",
    "Grammar as you type": "Проверять грамматику при вводе",
    "Granted at {time}": "Выдано {time}",
    "Grayscale": "Оттенки серого",
    "Grayscale printing is not supported by this printer.": (
        "Этот принтер не поддерживает печать в оттенках серого."
    ),
    "Gridlines": "Сетка",
    "HTML": "HTML (веб-страница)",
    "HTML (.html)": "HTML (файл .html)",
    "Headings": "Заголовки",
    "Help": "Справка",
    "Hidden bookmarks": "Скрытые закладки",
    "Hide Advanced Diagnostics": "Скрыть расширенную диагностику",
    "Hide Details": "Скрыть подробности",
    "Home": "Главная",
    "How many recent files to keep.": "Сколько недавних файлов хранить.",
    "Ignore uppercase words": "Игнорировать слова заглавными буквами",
    "Images & shapes": "Изображения и фигуры",
    "Include page colors in print output.": "Включать цвета страниц в вывод для печати.",
    "Include tracked changes and comments in the printed output.": (
        "Включать исправления и примечания в печатный вывод."
    ),
    "Included tools": "Включённые инструменты",
    "Incoming Meshranium content": "Входящее содержимое Meshranium",
    "Info": "Сведения",
    "Insert": "Вставка",
    "Insert Endnote": "Вставить концевую сноску",
    "Insert Field": "Вставить поле",
    "Insert Footnote": "Вставить сноску",
    "Inspector": "Инспектор",
    "Interface language": "Язык интерфейса",
    "Interface locale coverage": "Покрытие локалей интерфейса",
    "Interface scale": "Масштаб интерфейса",
    "Interpolate mouse-wheel scrolling for fluid page motion.": (
        "Сглаживать прокрутку колесом мыши для плавного движения страниц."
    ),
    "Issues": "Ошибки",
    "Italic": "Курсив",
    "Just now": "Только что",
    "Keep a backup copy": "Сохранять резервную копию",
    "Keep recently opened files on Home.": "Показывать недавние файлы на главной.",
    "Keep the previous saved file next to the new one.": (
        "Сохранять предыдущий файл рядом с новым."
    ),
    "Keyboard Shortcuts...": "Сочетания клавиш...",
    "Landscape": "Альбомная",
    "Language": "Язык",
    "Language and text data": "Язык и текстовые данные",
    "Language data": "Языковые данные",
    "Language of Ribbon tabs.": "Язык вкладок ленты.",
    "Layout": "Макет",
    "Layout Options": "Параметры макета",
    "Layout and measurement": "Вёрстка и измерения",
    "Layout paused - page list unavailable until layout completes.": (
        "Макет приостановлен - список страниц недоступен до завершения."
    ),
    "Leave out created, modified and printed times.": (
        "Не включать время создания, изменения и печати."
    ),
    "Leave out document creator and last-modified-by.": (
        "Не включать создателя и последнего изменившего."
    ),
    "Legal": "Правовая информация",
    "Legal notices": "Правовые уведомления",
    "Letter": "Letter (США)",
    "Libraries / licenses": "Библиотеки / лицензии",
    "License": "Лицензия",
    "Licenses": "Лицензии",
    "Listening": "Прослушивание",
    "Listening. Allowed apps on this device can reach SolidWriting.": (
        "Ожидание подключений. Разрешённые приложения на этом устройстве могут обращаться к"
        " "
        "SolidWriting."
    ),
    "Live Window": "Живое окно",
    "Live endpoint": "Живая конечная точка",
    (
        "Local IPC bridge for desktop, mobile and extension integrations; it is not an AI "
        "model and stays off by default."
    ): (
        "Локальный мост IPC для интеграций с настольными приложениями, мобильными "
        "устройствами и расширениями; это не модель ИИ, по умолчанию выключен."
    ),
    "Local JSON automation": "Локальная автоматизация JSON",
    "Local LLM Service": "Локальная служба LLM",
    "Local Relay": "Локальный ретранслятор",
    "Local channel: {endpoint}": "Локальный канал: {endpoint}",
    "Local data and components": "Локальные данные и компоненты",
    "Local summary service URL": "URL локальной службы сводки",
    "Location": "Расположение",
    "Long edge": "Длинный край",
    "MCP client configuration": "Конфигурация клиента MCP",
    "MCP stdio tools": "Инструменты stdio MCP",
    (
        "Macro-enabled OOXML package for workflows that require a .docm container; exported "
        "files strip macros."
    ): (
        "Пакет OOXML с поддержкой макросов для сценариев, которым нужен контейнер .docm; в "
        "экспортируемых файлах макросы удаляются."
    ),
    "Markdown": "Markdown (разметка)",
    "Markdown (.md)": "Markdown (файл .md)",
    "Markdown Source": "Исходный код Markdown",
    "Markdown text with lightweight formatting for notes, documentation and the web.": (
        "Текст Markdown с простым форматированием для заметок, документации и веба."
    ),
    "Marks": "Закладки",
    "Markup printing is not available.": "Печать разметки недоступна.",
    "Measurement scale shown on horizontal and vertical rulers.": (
        "Шкала измерений на горизонтальной и вертикальной линейках."
    ),
    "Menu bar": "Строка меню",
    "Meshranium": "Meshranium",
    "Meshranium Connect": "Meshranium Connect",
    "Meshranium Connect answered on 127.0.0.1:{port}.": (
        "Meshranium Connect ответил на 127.0.0.1:{port}."
    ),
    "Meshranium Connect is off. Turn it on first.": (
        "Meshranium Connect выключен. Сначала включите его."
    ),
    "Meshranium Links": "Ссылки Meshranium",
    "Meshranium Mobile": "Meshranium Mobile",
    "Meshranium request": "Запрос Meshranium",
    "Mini Toolbar on selection": "Мини-панель при выделении",
    "Minimal": "Минимальный",
    "Mobile density": "Плотность на мобильных",
    "Moby Hyphenator II": "Moby Hyphenator II (переносы)",
    "Models": "Модели",
    "More print settings": "Дополнительные параметры печати",
    "Mouse wheel scroll speed": "Скорость прокрутки колесом мыши",
    "Multiple Pages": "Несколько страниц",
    "My templates": "Мои шаблоны",
    "Navigation": "Навигация",
    "Needs attention": "Требует внимания",
    "New": "Создать",
    "No activity yet.": "Журнал пока пуст.",
    "No apps allowed yet.": "Пока нет разрешённых приложений.",
    "No folder selected.": "Папка не выбрана.",
    "No generative models are bundled": "Генеративные модели не входят в комплект",
    "No images, shapes, tables or equations yet.": (
        "Пока нет изображений, фигур, таблиц или формул."
    ),
    "No matches": "Совпадений нет",
    "No matching settings": "Нет подходящих настроек",
    "No pages match the selected options.": (
        "Ни одна страница не соответствует выбранным параметрам."
    ),
    "No pages will be printed.": "Ни одна страница не будет напечатана.",
    "No personal templates found.": "Личные шаблоны не найдены.",
    "No personal templates match.": "Подходящих личных шаблонов нет.",
    "No preview available.": "Предпросмотр недоступен.",
    "No printer is selected.": "Принтер не выбран.",
    "No recent file matches \"{query}\".": "Нет недавних файлов, соответствующих «{query}».",
    "No recent files": "Нет недавних файлов",
    "No recent files yet": "Недавних файлов пока нет",
    "No recovery drafts yet. AutoRecovery saves unsaved edits every minute.": (
        "Черновиков восстановления пока нет. Автосохранение сохраняет несохранённые правки "
        "каждую минуту."
    ),
    "No saved approvals.": "Сохранённых одобрений нет.",
    "No scaling": "Без масштабирования",
    "No selected pages are available.": "Нет доступных выбранных страниц.",
    "No selection is available.": "Нет доступного выделения.",
    (
        "No spell-check dictionary is bundled. Optional Hunspell-style .dic files are "
        "loaded from the configured Dictionaries folder, plus the user's custom word list."
    ): (
        "Словарь проверки правописания не входит в комплект. Необязательные файлы .dic "
        "формата Hunspell загружаются из указанной папки словарей вместе с пользовательским"
        " "
        "списком слов."
    ),
    "No styles defined.": "Стили не заданы.",
    "No templates available.": "Шаблоны недоступны.",
    "No templates folder configured.": "Папка шаблонов не настроена.",
    "No tests run yet.": "Проверки ещё не выполнялись.",
    "Normal": "Обычный",
    "Not available in this build.": "Недоступно в этой сборке.",
    (
        "Not bundled. Optional Hunspell-style .dic files are loaded from the configured "
        "Dictionaries folder with no network access."
    ): (
        "Не входит в комплект. Необязательные файлы .dic формата Hunspell загружаются из "
        "указанной папки словарей без доступа к сети."
    ),
    "Not checked": "Не проверено",
    "Not set": "Не задано",
    "Number of copies to print.": "Количество копий для печати.",
    "Number of document pages printed on each sheet.": (
        "Количество страниц документа на одном листе."
    ),
    "ODT (OpenDocument)": "ODT (документ OpenDocument)",
    "OTT (Template)": "OTT (шаблон)",
    "Objects": "Объекты",
    "Odd pages": "Нечётные страницы",
    "Off": "Выкл.",
    "Off (explicit opt-in required)": "Выкл. (требуется явное согласие)",
    "Off. Nothing is listening on this device.": (
        "Выкл. На этом устройстве ничего не прослушивается."
    ),
    "On": "Вкл.",
    "On startup": "При запуске",
    "One Page": "Одна страница",
    "One word per line or comma-separated": "По одному слову в строке или через запятую",
    "One-sided": "Односторонняя",
    "Only connections from 127.0.0.1 are accepted during this session.": (
        "Во время этого сеанса принимаются только подключения с 127.0.0.1."
    ),
    "Open": "Открыть",
    "Open Document": "Открыть документ",
    "Open Folder": "Открыть папку",
    "Open Settings": "Открыть параметры",
    "Open Template": "Открыть шаблон",
    "Open a document from this device": "Открыть документ на этом устройстве",
    "Open a document from this device or recent files": (
        "Открыть документ с этого устройства или из недавних файлов"
    ),
    "Open a template file from this device": "Открыть файл шаблона на этом устройстве",
    "Open document": "Открыть документ",
    "Open print preview": "Открыть предпросмотр печати",
    "Open selected recent document": "Открыть выбранный недавний документ",
    "Open template": "Открыть шаблон",
    "Open the selected file": "Открыть выбранный файл",
    "Open the selected recent document": "Открыть выбранный недавний документ",
    "Open the selected recovery draft as an unsaved copy. Your original file stays unchanged.": (
        "Открыть выбранный черновик восстановления как несохранённую копию. Исходный файл "
        "останется без изменений."
    ),
    "Open the system printer properties and options.": (
        "Открыть свойства и параметры системного принтера."
    ),
    "OpenDocument Template (.ott)": "Шаблон OpenDocument (.ott)",
    "OpenDocument Text (.odt)": "Текст OpenDocument (.odt)",
    "OpenDocument template with preset styles and page setup for new documents.": (
        "Шаблон OpenDocument с готовыми стилями и параметрами страницы для новых документов."
    ),
    "Optional. Routes allowed requests through 127.0.0.1 for up to 5 minutes at a time.": (
        "Необязательно. Направляет разрешённые запросы через 127.0.0.1 на срок до 5 минут за раз."
    ),
    "Options": "Параметры",
    "Order the list by name, or by position in the document": (
        "Сортировать список по имени или по положению в документе"
    ),
    "Orientation": "Ориентация",
    "Outline": "Структура",
    "PDF (.pdf)": "PDF (файл .pdf)",
    "PDF (Export)": "PDF (экспорт)",
    "Page": "Страница",
    "Page Width": "По ширине страницы",
    "Page parity": "Чётность страниц",
    "Page selection": "Выбор страниц",
    "Page size": "Размер страницы",
    "Page {current} of {total}": "Стр. {current} из {total}",
    "Page {number}": "Страница {number}",
    "Pages": "Страницы",
    "Pages and ranges": "Страницы и диапазоны",
    "Pages per sheet": "Страниц на листе",
    "Paper size used for new documents created from the Start Screen.": (
        "Размер бумаги для новых документов, создаваемых с начального экрана."
    ),
    "Paper tint for uncolored pages.": "Оттенок бумаги для страниц без цвета.",
    "Paragraph": "Абзац",
    "Paragraphs & blocks": "Абзацы и блоки",
    "Parity": "Чётность",
    "Paste": "Вставить",
    "Path is not a folder": "Путь не является папкой",
    "Personal .dotx and .ott templates in this folder appear on the Start screen.": (
        "Личные шаблоны .dotx и .ott из этой папки отображаются на начальном экране."
    ),
    "Personal template": "Личный шаблон",
    "Personal templates": "Личные шаблоны",
    "Picture Format": "Формат рисунка",
    "Pin": "Закрепить",
    "Pin or unpin selected recent file": "Закрепить или открепить выбранный недавний файл",
    "Pin or unpin the selected recent file": "Закрепить или открепить выбранный недавний файл",
    "Plain text (.txt)": "Обычный текст (.txt)",
    "Portrait": "Книжная",
    "Preparing pages…": "Подготовка страниц…",
    "Preview and save redacted local diagnostics": (
        "Просмотр и сохранение обезличенной локальной диагностики"
    ),
    "Preview zoom": "Масштаб предпросмотра",
    "Print": "Печать",
    "Print Layout": "Макет для печати",
    "Print Markup": "Печать разметки",
    "Print all pages, or only odd or even numbered pages.": (
        "Печатать все страницы или только нечётные либо чётные."
    ),
    "Print copies in page order (collated).": "Печатать копии в порядке страниц (с разбивкой).",
    "Print page backgrounds": "Печатать фон страниц",
    "Print pages in grayscale.": "Печатать страницы в оттенках серого.",
    "Print preview...": "Предпросмотр печати...",
    "Printer": "Принтер",
    "Printer Properties": "Свойства принтера",
    "Printer properties": "Свойства принтера",
    "Printer properties are not available for this printer.": (
        "Свойства принтера недоступны для этого принтера."
    ),
    "Privacy": "Конфиденциальность",
    (
        "Private local link between SolidWriting and Meshranium apps on this device. Off by"
        " "
        "default."
    ): (
        "Частная локальная связь между SolidWriting и приложениями Meshranium на этом "
        "устройстве. По умолчанию выключена."
    ),
    "Project links": "Ссылки проекта",
    "Project maintainer: {author}": "Сопровождающий проекта: {author}",
    "Proofing": "Правописание",
    "Proofing dictionaries": "Словари проверки",
    "Proofing language": "Язык проверки",
    "Properties...": "Свойства...",
    (
        "Public-domain word list compiled into the automatic hyphenation table at "
        "unified_libs/hyphenation/hyph_data.py."
    ): (
        "Общедоступный список слов, включённый в таблицу автоматических переносов в "
        "unified_libs/hyphenation/hyph_data.py."
    ),
    "RTF (Rich Text)": "RTF (форматированный текст)",
    "Range": "Диапазон",
    "Reachable ({ms} ms)": "Доступен ({ms} мс)",
    "Read Mode": "Режим чтения",
    "Recent Activity": "Последние события",
    "Recent Meshranium activity": "Последние события Meshranium",
    "Recent documents": "Недавние документы",
    "Recent documents limit": "Лимит недавних документов",
    "Recover": "Восстановить",
    "Recover Documents": "Восстановить документы",
    "Recover unsaved drafts": "Восстановить несохранённые черновики",
    "Recovered document": "Восстановленный документ",
    "Recovery drafts": "Черновики восстановления",
    "Recovery storage is unavailable on this device.": (
        "Хранилище восстановления недоступно на этом устройстве."
    ),
    "References": "Ссылки",
    "Refresh": "Обновить",
    "Refresh page references in the output.": "Обновлять ссылки на страницы в выводе.",
    "Refresh personal templates": "Обновить личные шаблоны",
    "Refresh preview": "Обновить предпросмотр",
    "Refresh printers": "Обновить список принтеров",
    "Refresh recovery drafts": "Обновить черновики восстановления",
    "Refresh the list of available printers.": "Обновить список доступных принтеров.",
    "Relay session:": "Сеанс ретрансляции:",
    "Relay:": "Ретранслятор:",
    "Reload personal templates from the templates folder": (
        "Перезагрузить личные шаблоны из папки шаблонов"
    ),
    "Reload the local recovery drafts list.": (
        "Перезагрузить список локальных черновиков восстановления."
    ),
    "Remove": "Удалить",
    "Remove author metadata on save": "Удалять метаданные автора при сохранении",
    "Remove selected recent document": "Удалить выбранный недавний документ",
    "Remove the selected file from recent documents. The file is not deleted.": (
        "Удалить выбранный файл из недавних документов. Сам файл не удаляется."
    ),
    "Remove this local recovery copy from this device. Original files are unaffected.": (
        "Удалить эту локальную копию восстановления с этого устройства. Исходные файлы не "
        "затрагиваются."
    ),
    "Remove timestamps on save": "Удалять метки времени при сохранении",
    "Rename": "Переименовать",
    "Rename bookmark": "Переименовать закладку",
    "Rename selected bookmark": "Переименовать выбранную закладку",
    "Reorder pages…": "Упорядочить страницы…",
    "Request from {app}": "Запрос от {app}",
    "Reset this text to its paragraph style": "Сбросить текст к стилю абзаца",
    "Reset to Defaults": "Сбросить по умолчанию",
    "Resolved folder": "Найденная папка",
    "Restore Draft": "Восстановить черновик",
    "Restore opens an unsaved copy. Your original file stays unchanged.": (
        "Восстановление открывает несохранённую копию. Исходный файл остаётся без изменений."
    ),
    "Restrict Editing": "Ограничить редактирование",
    "Return to the document": "Вернуться к документу",
    "Return to the document without opening a recovery draft.": (
        "Вернуться к документу, не открывая черновик восстановления."
    ),
    "Review": "Рецензирование",
    "Review before applying. Nothing changes until you choose Apply.": (
        "Проверьте перед применением. Ничего не изменится, пока вы не выберете «Применить»."
    ),
    (
        "Review the redacted diagnostics below. The zip is created locally and is never "
        "uploaded automatically."
    ): (
        "Проверьте обезличенную диагностику ниже. Архив zip создаётся локально и никогда не"
        " "
        "загружается автоматически."
    ),
    "Revoke Selected Approval": "Отозвать выбранное одобрение",
    "Ribbon": "Лента",
    "Rich Text Format (.rtf)": "Формат Rich Text (.rtf)",
    "Rich Text Format for older word processors and cross-application exchange.": (
        "Формат Rich Text для старых текстовых процессоров и обмена между приложениями."
    ),
    "Ruler": "Линейка",
    "Ruler units": "Единицы линейки",
    "Running": "Работает",
    "Sage": "Шалфей",
    "Save": "Сохранить",
    "Save As": "Сохранить как",
    "Save Redacted Diagnostics Zip": "Сохранить zip обезличенной диагностики",
    "Save Redacted Zip...": "Сохранить обезличенный zip...",
    "Save a copy in the selected format": "Сохранить копию в выбранном формате",
    "Save a local recovery snapshot every minute after changes.": (
        "Сохранять локальный снимок восстановления каждую минуту после изменений."
    ),
    "Save as PDF": "Сохранить как PDF",
    "Save as PDF (default)": "Сохранить как PDF (по умолчанию)",
    "Save changes to the current document": "Сохранить изменения в текущем документе",
    "Save changes to the current file after edits.": (
        "Сохранять изменения в текущем файле после правок."
    ),
    "Save current document": "Сохранить текущий документ",
    "Save current document as": "Сохранить текущий документ как",
    "Save export copy": "Сохранить экспортируемую копию",
    "Save print output": "Сохранить вывод для печати",
    "Save the current document under a new name or format": (
        "Сохранить текущий документ под новым именем или в другом формате"
    ),
    "Save these pages as PDF": "Сохранить эти страницы как PDF",
    "Saved": "Сохранено",
    "Saved Approvals": "Сохранённые одобрения",
    "Saved redacted diagnostics to {path}": "Обезличенная диагностика сохранена в {path}",
    "Saved snapshot from {when}": "Сохранённый снимок от {when}",
    "Scale the document to fit a paper size or page.": (
        "Масштабировать документ под размер бумаги или страницы."
    ),
    "Scale to paper size": "По размеру бумаги",
    "Scope": "Область",
    "Screen paper color": "Цвет бумаги на экране",
    "Search commands and help...": "Поиск команд и справки...",
    "Search contributors...": "Поиск участников...",
    "Search recent files...": "Поиск недавних файлов...",
    "Search settings...": "Поиск настроек...",
    "Search templates...": "Поиск шаблонов...",
    "Sections": "Разделы",
    "Selected pages": "Выбранные страницы",
    "Selection": "Выделение",
    "Selection Pane": "Область выделения",
    "Send Active Document": "Отправить активный документ",
    "Send a local status request to SolidWriting.": (
        "Отправить локальный запрос состояния в SolidWriting."
    ),
    "Send the active document through the local relay.": (
        "Отправить активный документ через локальный ретранслятор."
    ),
    "Sender, recipient, and formal body.": "Отправитель, получатель и официальный текст.",
    "Sending the active document...": "Отправка активного документа...",
    "Sent the active document through the local relay.": (
        "Активный документ отправлен через локальный ретранслятор."
    ),
    "Settings": "Параметры",
    "Shape Format": "Формат фигуры",
    "Short edge": "Короткий край",
    "Shortcuts": "Сочетания клавиш",
    "Show": "Показать",
    "Show Advanced Diagnostics": "Показать расширенную диагностику",
    "Show Details": "Показать подробности",
    "Show KeyTips with Alt": "Показывать подсказки клавиш при нажатии Alt",
    "Show Ribbon shortcut badges when you press Alt.": (
        "Показывать значки сочетаний клавиш ленты при нажатии Alt."
    ),
    "Show document statistics and file details": (
        "Показывать статистику документа и сведения о файле"
    ),
    "Show guides and snap while dragging an object.": (
        "Показывать направляющие и привязку при перетаскивании объекта."
    ),
    "Show hidden \"_\"-prefixed bookmarks too": (
        "Показывать также скрытые закладки с префиксом \"_\""
    ),
    "Show templates and recent files when launched without a document.": (
        "Показывать шаблоны и недавние файлы при запуске без документа."
    ),
    "Show the floating format bar over selected text.": (
        "Показывать плавающую панель форматирования над выделенным текстом."
    ),
    "Show the menu bar only on demand, or always.": (
        "Показывать строку меню только по необходимости или всегда."
    ),
    "Shown on new comments and suggested edits.": (
        "Отображается в новых примечаниях и предложенных правках."
    ),
    "Single-file OpenDocument XML for tools and version control.": (
        "Однофайловый OpenDocument XML для инструментов и контроля версий."
    ),
    "Size": "Размер",
    "Size of text and controls across the app. Steps run from 50% to 200%.": (
        "Размер текста и элементов управления во всём приложении. Шаги от 50% до 200%."
    ),
    "Skip abbreviations in capitals when checking spelling.": (
        "Пропускать сокращения заглавными буквами при проверке правописания."
    ),
    "Slow": "Медленно",
    "Smart alignment guides": "Умные направляющие выравнивания",
    "Smooth caret glide": "Плавное скольжение курсора",
    "Smooth scrolling": "Плавная прокрутка",
    "Smooth zoom animation": "Плавная анимация масштаба",
    "Snap to Grid": "Привязка к сетке",
    "SolidWriting (self)": "SolidWriting (само приложение)",
    "SolidWriting could not complete the request: {message}": (
        "SolidWriting не удалось выполнить запрос: {message}"
    ),
    (
        "SolidWriting does not bundle, download, or call generative AI models. There is no "
        "model runtime or model service in the application. Editing, layout, proofing and "
        "export run locally on this device."
    ): (
        "SolidWriting не включает, не загружает и не вызывает генеративные модели ИИ. В "
        "приложении нет среды выполнения моделей или службы моделей. Редактирование, "
        "вёрстка, проверка и экспорт выполняются локально на этом устройстве."
    ),
    "SolidWriting is busy with another request. Try again in a moment.": (
        "SolidWriting занят другим запросом. Повторите попытку через мгновение."
    ),
    "SolidWriting is created and maintained by {author}.": (
        "SolidWriting создаётся и поддерживается {author}."
    ),
    "SolidWriting is ready": "SolidWriting готов к работе",
    "Sort by Location": "По положению",
    "Sort by Name": "По имени",
    "Spelling as you type": "Проверять правописание при вводе",
    "Start Screen": "Начальный экран",
    "Start from a clean page.": "Начните с чистой страницы.",
    "Start screen and recent documents": "Начальный экран и недавние документы",
    "Starting the local service...": "Запуск локальной службы...",
    "Starting...": "Запуск...",
    "Statistic shown in the footer.": "Показатель, отображаемый в нижнем колонтитуле.",
    "Status bar count": "Счётчик в строке состояния",
    "Stopped": "Остановлено",
    "Styled web page for viewing and sharing in a browser.": (
        "Оформленная веб-страница для просмотра и обмена в браузере."
    ),
    "Styles": "Стили",
    "Suggesting": "Исправления",
    "Summary": "Сводка",
    "Support": "Поддержка",
    "Supports Meshranium Protocol v1 and v2.": "Поддерживает протокол Meshranium v1 и v2.",
    "Switch Modes": "Сменить режим",
    "System default printer": "Системный принтер по умолчанию",
    "TOC Options": "Параметры оглавления",
    "Table Design": "Конструктор таблиц",
    "Table Layout": "Макет таблицы",
    "Table of Contents": "Оглавление",
    "Tables": "Таблицы",
    "Tabloid": "Tabloid (США)",
    "Target": "Назначение",
    "Target:": "Назначение:",
    "Technical details": "Технические подробности",
    "Template file not found: {name}": "Файл шаблона не найден: {name}",
    "Templates": "Шаблоны",
    "Templates folder": "Папка шаблонов",
    "Test Connection": "Проверить подключение",
    "Testing the local connection...": "Проверка локального подключения...",
    (
        "The local authorization token did not match. Restart Meshranium Connect and "
        "SolidWriting, then try again."
    ): (
        "Локальный токен авторизации не совпал. Перезапустите Meshranium Connect и "
        "SolidWriting, затем повторите попытку."
    ),
    "The local relay is off until you enable a short session.": (
        "Локальный ретранслятор выключен, пока вы не включите короткий сеанс."
    ),
    "The local relay is off. Enable a session to check it.": (
        "Локальный ретранслятор выключен. Включите сеанс, чтобы проверить его."
    ),
    "The local relay is off. Turn on a relay session to send the document.": (
        "Локальный ретранслятор выключен. Включите сеанс ретрансляции, чтобы отправить документ."
    ),
    "The printer could not start the next sheet.": (
        "Принтеру не удалось начать печать следующего листа."
    ),
    "The printer could not start.": "Принтеру не удалось начать печать.",
    "The printer {name} is not available.": "Принтер {name} недоступен.",
    "The request could not be read: {message}": "Не удалось прочитать запрос: {message}",
    "The request failed: {message}": "Запрос не выполнен: {message}",
    "Theme": "Тема",
    (
        "Third-party components and bundled font families are credited in the Libraries / "
        "licenses tab and in THIRD_PARTY_NOTICES.md."
    ): (
        "Сторонние компоненты и встроенные семейства шрифтов перечислены на вкладке "
        "«Библиотеки / лицензии» и в THIRD_PARTY_NOTICES.md."
    ),
    "Third-party libraries": "Сторонние библиотеки",
    "This printer supports one-sided printing only.": (
        "Этот принтер поддерживает только одностороннюю печать."
    ),
    "This request was blocked by your permission settings. Allow the app under Allowed Apps.": (
        "Запрос заблокирован настройками разрешений. Разрешите приложение в разделе "
        "«Разрешённые приложения»."
    ),
    "This source is not allowed. Check Allowed Apps or the relay session.": (
        "Этот источник не разрешён. Проверьте «Разрешённые приложения» или сеанс ретрансляции."
    ),
    "Tool": "Инструмент",
    "Toolbar": "Панель инструментов",
    "Touch mode simulation": "Имитация сенсорного режима",
    "Track recent documents": "Отслеживать недавние документы",
    "Turkish": "Турецкий",
    "Turn Off Meshranium Connect": "Выключить Meshranium Connect",
    "Turn Off Relay": "Выключить ретранслятор",
    "Turn On Meshranium Connect": "Включить Meshranium Connect",
    "Turn on Meshranium Connect to accept requests from allowed apps.": (
        "Включите Meshranium Connect, чтобы принимать запросы от разрешённых приложений."
    ),
    "Turn on Meshranium Connect to test the connection.": (
        "Включите Meshranium Connect, чтобы проверить подключение."
    ),
    "Turn on a relay session to check it.": "Включите сеанс ретрансляции, чтобы проверить его.",
    "Two-sided": "Двусторонняя",
    "Two-sided printing is not supported by this printer.": (
        "Этот принтер не поддерживает двустороннюю печать."
    ),
    "Unavailable: {reason}": "Недоступно: {reason}",
    "Underline": "Подчёркнутый",
    "Underline repeated words in the current paragraph.": (
        "Подчёркивать повторяющиеся слова в текущем абзаце."
    ),
    "Underline words missing from the dictionary.": (
        "Подчёркивать слова, отсутствующие в словаре."
    ),
    "Undo": "Отменить",
    "Undone.": "Отменено.",
    "Unformatted plain text for simple readers, scripts and portable notes.": (
        "Неформатированный обычный текст для простых программ чтения, скриптов и переносных"
        " "
        "заметок."
    ),
    "Unicode Character Database 17.0 tables for segmentation, bidi and text preparation.": (
        "Таблицы Unicode Character Database 17.0 для сегментации, двунаправленного письма и"
        " "
        "подготовки текста."
    ),
    "Unicode Character Database 17.0.0": "База символов Unicode 17.0.0",
    (
        "Unicode License V3. Used for segmentation, bidi and text tables; attribution is in"
        " "
        "NOTICE and THIRD_PARTY_NOTICES.md."
    ): (
        "Лицензия Unicode V3. Используется для таблиц сегментации, двунаправленного письма "
        "и текста; атрибуция указана в NOTICE и THIRD_PARTY_NOTICES.md."
    ),
    "Unicode text data": "Текстовые данные Unicode",
    "Unpin": "Открепить",
    "Unsaved": "Не сохранено",
    "Untitled": "Без названия",
    "Update Table": "Обновить таблицу",
    "Update fields before printing": "Обновлять поля перед печатью",
    "Use Browse to open a document.": "Нажмите «Обзор», чтобы открыть документ.",
    "Use touch-sized handles and hit targets.": (
        "Использовать маркеры и области нажатия размером для касаний."
    ),
    "Version": "Версия",
    "Vertical Ruler": "Вертикальная линейка",
    "View": "Вид",
    "Viewing": "Просмотр",
    "Views": "Режимы просмотра",
    "Waiting for layout...": "Ожидание вёрстки...",
    "Waiting for the local reply...": "Ожидание локального ответа...",
    "Watermark": "Подложка",
    "Web Layout": "Веб-макет",
    "Welcome to SolidWriting": "Добро пожаловать в SolidWriting",
    "White": "Белый",
    "OOXML document (.docx)": "Документ OOXML (.docx)",
    "OOXML macro-enabled (.docm)": "Документ OOXML с макросами (.docm)",
    "Words": "Слова",
    (
        "Works with Meshranium Connect and Meshranium Mobile on this device. Turn on the "
        "connection above to begin."
    ): (
        "Работает с Meshranium Connect и Meshranium Mobile на этом устройстве. Включите "
        "подключение выше, чтобы начать."
    ),
    "Yesterday": "Вчера",
    "Your name": "Ваше имя",
    "Zoom": "Масштаб",
    "Zoom In": "Увеличить",
    "Zoom Out": "Уменьшить",
    "Zoom in": "Увеличить",
    "Zoom in (Ctrl++)": "Увеличить (Ctrl++)",
    "Zoom out": "Уменьшить",
    "Zoom out (Ctrl+-)": "Уменьшить (Ctrl+-)",
    "allowed": "разрешено",
    "allowed apps": "разрешённые приложения",
    "blocked": "заблокировано",
    "check relay": "проверка ретранслятора",
    "could not be read": "не удалось прочитать",
    "disable relay": "выключение ретранслятора",
    "e.g. 1, 3-5": "например, 1, 3-5",
    "enable relay": "включение ретранслятора",
    "locales": "локали",
    "no response": "нет ответа",
    "not a directory": "не является каталогом",
    "not found": "не найдено",
    "relay session is off": "сеанс ретрансляции выключен",
    "removed": "удалено",
    "revoke approval": "отзыв одобрения",
    "uKick Browser Extension": "Расширение браузера uKick",
    "unknown error": "неизвестная ошибка",
    "{chars} character": "{chars} знак",
    "{chars} characters": "{chars} знаков",
    "{chars} characters (no spaces)": "{chars} знаков (без пробелов)",
    "{chars} characters (with spaces)": "{chars} знаков (с пробелами)",
    "{count} apps allowed.": "Разрешено приложений: {count}.",
    "{count} copies": "{count} копий",
    "{count} of {total} recent files": "{count} из {total} недавних файлов",
    "{count} personal templates": "{count} личных шаблонов",
    "{count} recent files": "{count} недавних файлов",
    "{count} recovery drafts ready.": "{count} черновиков восстановления готово.",
    "{count} saved approvals.": "Сохранено одобрений: {count}.",
    "{days} days ago": "{days} дн. назад",
    (
        "{families} bundled families ({faces} TTF files) under SIL OFL 1.1 ship with their "
        "license files in solidwriting/assets/fonts/. Additional OFL 1.1 license records "
        "for Source Sans 3, Source Serif 4, Inter and JetBrains Mono are included without "
        "bundling those font files. See THIRD_PARTY_NOTICES.md."
    ): (
        "{families} встроенных семейств шрифтов ({faces} файлов TTF) по лицензии SIL OFL "
        "1.1 поставляются с файлами лицензий в solidwriting/assets/fonts/. Дополнительные "
        "записи лицензии OFL 1.1 для Source Sans 3, Source Serif 4, Inter и JetBrains Mono "
        "включены без самих файлов шрифтов. См. THIRD_PARTY_NOTICES.md."
    ),
    (
        "{families} font families ({faces} TTF files) under SIL OFL 1.1 are bundled for "
        "rendering, measurement and PDF export."
    ): (
        "{families} семейств шрифтов ({faces} файлов TTF) по лицензии SIL OFL 1.1 встроены "
        "для отрисовки, измерений и экспорта PDF."
    ),
    "{group} settings": "Настройки: {group}",
    "{hours} h ago": "{hours} ч назад",
    "{minutes} min ago": "{minutes} мин назад",
    "{printed} of {total} pages will be printed": (
        "{printed} из {total} страниц будет напечатано"
    ),
    "{words} word": "{words} слово",
    "{words} words": "{words} слов",
    "Add Shape": "Добавить фигуру",
    "Arrange": "Упорядочить",
    "Color": "Цвет",
    "Columns Dialog": "Колонки",
    "Commands": "Команды",
    "Drawing Tools": "Инструменты рисования",
    "Eraser": "Ластик",
    "Find in document": "Найти в документе",
    "Highlighter": "Маркер",
    "More commands (Ctrl+K)": "Ещё команды (Ctrl+K)",
    "No Space": "Без интервала",
    "No matching files.": "Совпадающих файлов нет.",
    "No recent documents yet.": "Недавних документов пока нет.",
    "Page Background": "Фон страницы",
    "Page Borders": "Границы страницы",
    "Page Color": "Цвет страницы",
    "Page Layout": "Разметка страницы",
    "Pen": "Перо",
    "Replace with": "Заменить на",
    "Select": "Выделить",
    "Thickness": "Толщина",
    "Sample": "Образец",
    "Heading 1": "Заголовок 1",
    "Default": "По умолчанию",
    "Blinking cursor": "Мигающий курсор",
    "Smooth cursor movement": "Плавное движение курсора",
    "Smooth zoom": "Плавное масштабирование",
    "Keyboard shortcut badges (Alt)": "Подсказки клавиш (Alt)",
    "Large touch controls": "Крупные сенсорные элементы",
    "Ask before opening incoming files": "Спрашивать перед открытием входящих файлов",
    "Allow local network relay": "Разрешить ретрансляцию в локальной сети",
    "Local script access": "Доступ локальных сценариев",
    "AI assistant tools (MCP)": "Инструменты ИИ-помощника (MCP)",
    'More tabs': 'Больше вкладок',
    'Colour': 'Цвет',
    'More colours…': 'Другие цвета…',
    'Font size (pt)': 'Размер шрифта (pt)',
    'Insert table': 'Вставить таблицу',
    'Insert shape': 'Вставить фигуру',
    'Web address': 'Веб-адрес',
    'This document': 'Этот документ',
    'Select a place in this document:': 'Выберите место в этом документе:',
    'No outline': 'Нет контура',
    'Paragraph / character style': 'Стиль абзаца / знака',
    'Opening {name}...': 'Открытие {name}...',
    'Exporting PDF': 'Экспорт PDF',
    'Exporting {name}...': 'Экспорт {name}...',
    'Reading file': 'Чтение файла',
    'Parsing document': 'Разбор документа',
    'Preparing layout': 'Подготовка макета',
    'Writing PDF': 'Запись PDF',
    '[Text]': '[Текст]',
    'Type your text here': 'Введите текст',
    'Show / Hide Text Pane': 'Показать / скрыть область текста',
    'Chart Data': 'Данные диаграммы',
    'Text Pane': 'Область текста',
    'Format Pane': 'Область формата',
    'Chart Design': 'Конструктор диаграмм',
    'Diagram Design': 'Конструктор схем',
    'Shape Tools': 'Работа с фигурами',
    'Picture Tools': 'Работа с рисунками',
    'Style': 'Стиль',
    'Edit Data': 'Изменить данные',
    'Switch Row/Col': 'Строка/столбец',
    'Colors': 'Цвета',
    'Reset': 'Сброс',
    'Chart Elements': 'Элементы диаграммы',
    'Create Graphic': 'Создать схему',
    'Layouts': 'Макеты',
    "All Fonts": "Все шрифты",
    "Body": "Основной текст",
    "Theme Fonts": "Шрифты темы",
}
