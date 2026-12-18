# DevChat

[![Windows tests](https://github.com/Tota-tota/DevChat/actions/workflows/windows-tests.yml/badge.svg?branch=main&event=push)](https://github.com/Tota-tota/DevChat/actions/workflows/windows-tests.yml) [![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

DevChat — локальный чат для Windows. В нём можно вести отдельные проекты, задавать вопросы по коду, прикладывать фотографии и искать свежую информацию со ссылками на источники.

## Что я сделал

- Настроил автоматический выбор модели по задаче, ручные режимы для Python и C# и переключение на резервную модель при лимитах.
- Добавил историю и память по проектам. Пользователь сам выбирает, какой контекст передавать онлайн-модели. Ключи хранятся в Диспетчере учётных данных Windows.
- Сделал браузерный интерфейс с Markdown, таблицами и блоками кода. Добавил доступ с iPhone по домашнему Wi-Fi через HTTPS с паролем.

**Стек** — Python 3.12+, SQLite, HTML/CSS/JavaScript, API Groq, OpenRouter и Gemini. Тесты на `unittest` запускаются в GitHub Actions на Windows.

## Как запустить

1. Скачайте или клонируйте репозиторий и установите [Python 3.12 или новее](https://www.python.org/downloads/windows/).
2. Запустите `Start-DevChat.cmd` и откройте [DevChat](http://127.0.0.1:8765), если браузер не открылся сам.
3. Демо доступно сразу. Для ответов моделей добавьте ключ поставщика в настройках, создайте проект и включите онлайн.

Дополнительные пакеты Python не нужны. Локальная проверка запускается командой `python -B -m unittest discover -v`. Тесты имитируют ответы поставщиков и не расходуют квоту.

[Настройка доступа с iPhone и хранение данных](docs/local-setup.md)
