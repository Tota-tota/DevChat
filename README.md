# DevChat

[![Windows tests](https://github.com/Tota-tota/DevChat/actions/workflows/windows-tests.yml/badge.svg?branch=main&event=push)](https://github.com/Tota-tota/DevChat/actions/workflows/windows-tests.yml)

DevChat — локальный чат для Windows с проектами, историей, памятью проекта, веб-поиском и режимами для разных задач. Онлайн-ответы требуют ключа поставщика модели.

## Запуск

1. Установи [Python 3.12 или новее](https://www.python.org/downloads/windows/).
2. Запусти **Start-DevChat.cmd** из папки проекта.
3. Если браузер сам не открылся, перейди на [DevChat на этом ПК](http://127.0.0.1:8765).

Дополнительные пакеты Python не нужны. Для другого порта можно запустить:

    python -B app.py --port 8770

Для живых ответов добавь ключи в настройках приложения и включи онлайн в новом проекте. Режим «Сложный код» использует OpenRouter GLM Free с Groq 120B в качестве резерва. Платёжный тариф проверяется в кабинете поставщика. История и память передаются только согласно разрешениям проекта.

## Структура

| Путь | Содержимое |
| --- | --- |
| app.py, Start-DevChat.cmd | Точка входа и запуск на Windows |
| devchat/cli.py, http_server.py, wifi.py | Запуск, HTTP, домашний HTTPS |
| devchat/application.py, api.py, conversation.py | Проекты, чаты, настройки и обработка сообщений |
| devchat/storage.py, windows_credentials.py | SQLite и Диспетчер учётных данных Windows |
| devchat/models.py, router.py, upstream.py | Модели, переключение и запросы к поставщикам |
| devchat/privacy.py, prompts.py, quota.py | Проверка данных, системные инструкции и сброс лимитов |
| devchat/web_search.py | Поиск и чтение страниц |
| ui/ | HTML, CSS, интерфейс чата и отрисовка Markdown |
| tests/ | Тесты с имитацией ответов поставщиков |

## Проверка

    python -B -m unittest discover -v

Тесты используют временные базы и не расходуют квоты.

## Где хранятся данные

История и настройки проекта хранятся в %LOCALAPPDATA%\DevChat\history.sqlite3. Ключи сохраняются в Диспетчере учётных данных Windows. Ключи вводятся только в настройках DevChat.

Домашний HTTPS настраивается отдельно. В PowerShell 7 запусти **Prepare-DevChat-WiFi.ps1** с параметром **-Address**, указав IPv4 домашнего адаптера. Затем запусти **Allow-DevChat-Home-WiFi.cmd** от администратора. Сертификат создаётся в %LOCALAPPDATA%\DevChat. Устанавливай его только на своё устройство. Ссылка выводится при запуске DevChat. После включения Wi-Fi в брандмауэре сервер принимает подключения из настроенной подсети домашней сети.
