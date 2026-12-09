# Restful Booker QA

[![Smoke CI](https://github.com/LyNuu/restful-booker-qa/actions/workflows/test.yml/badge.svg?branch=main&event=push)](https://github.com/LyNuu/restful-booker-qa/actions/workflows/test.yml?query=branch%3Amain+event%3Apush)

Автотесты сервиса бронирования Restful Booker Platform. Проект покрывает гостевой поиск и оформление брони, работу администратора, контракты API и согласованность данных между сервисами.

[Запуски и Allure](https://github.com/LyNuu/restful-booker-qa/actions/workflows/test.yml) · [Результаты и дефекты](QA-RESULTS.md) · [Инструкция по запуску](docs/running-tests.md) · [Спецификация](restful-booker-test-cases.md)

## Что проверяется

| Набор | Кейсы | Пример проверки |
| --- | ---: | --- |
| [API](tests/python/api) · pytest, httpx | 50 | Создание, чтение, изменение и удаление брони, границы полей и конфликт дат |
| [Интеграция](tests/python/integration) · pytest, httpx, Playwright | 15 | Созданная бронь появляется в Report и меняет доступность в Room |
| [E2E](tests/python/e2e) · pytest, Playwright, httpx | 7 | Гость завершает бронь в браузере, тест сверяет запись через Booking API |
| [UI](tests/ui) · Playwright Test | 28 | Поля дат, расчёт цены, отмена и сообщения об ошибках |

Каждый кейс сохраняет ID из спецификации. Для проверок с записью фикстуры создают синтетические данные и удаляют свои записи после теста.

## Отчёт Allure

Allure объединяет результаты pytest и Playwright Test в один HTML. В нём можно открыть кейс, посмотреть шаги, причину падения и доступные вложения. Браузерные ошибки сопровождаются маскированными скриншотами.

Откройте запуск в **Actions**, скачайте артефакт **allure-report** и откройте `index.html` из архива. Превью ниже снято с реального публичного smoke.

[![Allure Report показывает шаги гостевого сценария E2E-07](docs/images/allure-smoke.png)](docs/images/allure-smoke.png)

## Быстрый запуск

Понадобятся Python 3.11+, Node.js 22+ и Java 17+ для генератора Allure. Создайте и активируйте виртуальное окружение, затем выполните команды.

```bash
python -m pip install -r requirements-test.txt
npm ci
python -m playwright install chromium
npx playwright install chromium
python scripts/allure_report.py --smoke
```

Команда прогонит восемь smoke-проверок против `automationintesting.online` и соберёт `artifacts/allure-report/index.html`. Smoke доходит до гостевой формы и отменяет её до отправки.

На push в `main` и на pull request те же проверки выполняются в CI. Полная регрессия и исследовательские кейсы запускаются на изолированном стенде. Другой стенд можно указать через `BASE_URL`. [Профили запуска и настройки CI](docs/running-tests.md)
