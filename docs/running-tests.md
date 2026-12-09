# Запуск тестов

[В проект](../README.md) · [Результаты и дефекты](../QA-RESULTS.md)

## Подготовка

Нужны Python 3.11+, Node.js 22+ и Java 17+ для сборки Allure.

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-test.txt
npm ci
python -m playwright install chromium
npx playwright install chromium
```

В PowerShell окружение можно активировать командой `.\.venv\Scripts\Activate.ps1` или вызывать `.\.venv\Scripts\python.exe` напрямую. Переменные задаются через `$env:TEST_PROFILE = 'public-smoke'`. При необходимости установите Chromium с `--with-deps` на Linux.

## Профили

| Профиль | Среда и назначение |
| --- | --- |
| `public-smoke` | Публичный сервис, восемь проверок чтения и навигации |
| `public-booking` | Один сценарий с записью и очисткой собственной брони |
| `isolated-regression` | Выделенный стенд для полной регрессии или отдельного набора Q |

Для smoke со свежим общим отчётом достаточно `python scripts/allure_report.py --smoke`. Готовый файл — `artifacts/allure-report/index.html`.

Для публичной записи передайте выданные владельцем учебные `ADMIN_USERNAME` и `ADMIN_PASSWORD` и выберите один сценарий из `E2E-01`, `INT-02`, `INT-05`.

```bash
export TEST_PROFILE=public-booking
python -m pytest -k E2E_01 \
  --alluredir=artifacts/allure-results/public-booking --clean-alluredir --allure-no-capture
python scripts/allure_report.py artifacts/allure-results/public-booking
```

Отдельная публичная Q-проверка читает отсутствующий номер.

```bash
TEST_PROFILE=public-smoke python -m pytest --q-only -k API_RM_03 \
  --alluredir=artifacts/allure-results/public-q --clean-alluredir --allure-no-capture
```

## Изолированная копия

Вариант с Docker требует JDK 26, Maven 3.9+, Docker с Compose и Git. Скрипт собирает ревизию из спецификации, поднимает сервисы и публикует UI с API на одном порту.

```bash
bash scripts/start-stand.sh
export TEST_PROFILE=isolated-regression BASE_URL=http://127.0.0.1:38083 TEST_TIMEZONE=UTC
export ADMIN_USERNAME=admin ADMIN_PASSWORD=password
RUN_DIR=$(mktemp -d)
python -m pytest tests/python --junitxml=artifacts/python-regression.xml \
  --alluredir="$RUN_DIR/python" --allure-no-capture
ALLURE_UI_RESULTS_DIR="$RUN_DIR/ui" npm test
python scripts/allure_report.py "$RUN_DIR/python" "$RUN_DIR/ui"
docker compose -p rbp-qa -f stand.compose.yml down
```

Для готового выделенного стенда укажите его `BASE_URL` и учебные данные. `RBP_SOURCE` и `RBP_PORT` задают путь к исходникам и порт копии, которую поднимает скрипт.

### Исследовательские проверки Q

Запускайте Q отдельным прогоном. Для Python используйте `--q-only`, для JavaScript — `TEST_Q=1`. Чтобы подписать отчёт как Q, передайте генератору `ALLURE_Q_ONLY=true`.

`INT-14` проверяет временный отказ Message. Для стенда из Compose задайте команды управления сервисом. Для удалённой копии понадобятся эквивалентные команды оператора.

```bash
export MESSAGE_STOP_COMMAND='docker compose -p rbp-qa -f stand.compose.yml stop rbp-message'
export MESSAGE_START_COMMAND='docker compose -p rbp-qa -f stand.compose.yml start rbp-message'
```

Если продуктовое ожидание для варианта ещё не согласовано, тест сохраняет наблюдение и получает `BLOCKED Q`. В Allure эта отметка видна в причине пропуска. JUnit-сводка учитывает её как `blocked`.

## GitHub Actions

На push в `main` или `master` и на pull request выполняется `public-smoke`. Для ручного запуска откройте **Actions → Restful Booker QA → Run workflow**.

- `public-smoke` запускает оба набора против публичного сервиса. Профиль работает без секретов.
- `isolated-regression` поднимает копию на раннерах. Опция `q_only` выполняет Q отдельно.
- `public-booking` запускает выбранный Python-кейс. Учебные `ADMIN_USERNAME` и `ADMIN_PASSWORD` добавляются в **Settings → Secrets and variables → Actions**.

Задача `allure-report` объединяет доступные результаты, в том числе при падении тестов. В **Artifacts** скачайте `allure-report` и откройте `index.html`. Отдельные артефакты раннеров содержат JUnit, браузерные скриншоты и Playwright HTML. `scripts/junit_summary.py` выводит числа `passed`, `failed`, `blocked` и `skipped`.
