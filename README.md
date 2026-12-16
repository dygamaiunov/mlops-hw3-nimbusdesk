# NimbusDesk — ДЗ 3 по MLOps

Реализация под обновлённое условие `ASSIGNMENT.md`: агент поддержки с RAG, памятью,
инструментами, SSE, PostgreSQL/pgvector и отдельным доменным HTTP API. Внешние модели —
Google Gemini через OpenAI-совместимый API; локальный GPU не нужен.

## Что реализовано

- FastAPI-агент и независимый FastAPI-сервис NimbusDesk;
- PostgreSQL + pgvector в Docker Compose, состояние сохраняется на именованном томе;
- версионирование документов, чанкирование и поиск только среди текущих `public`-документов;
- baseline и candidate, различающиеся только весом словарного переранжирования;
- tool calling с JSON Schema, проверкой аргументов и allowlist сервисов;
- серверная идентичность по Bearer-токену; `user_id` и `tenant_id` модель не задаёт;
- подготовка обращения и отдельное подтверждение;
- идемпотентная запись в доменном API по `Idempotency-Key`;
- диалоги, сообщения, память, предложения, запросы и трассы в PostgreSQL;
- семантическая память с версиями, удалением и изоляцией владельцев;
- SSE-события `start`, `tool`, `proposal`, `text`, `error`, `finish`;
- повтор HTTP-запроса по ключу идемпотентности и HTTP 409 на параллельный запрос;
- ограничения времени, шагов и повторов инструментов;
- evaluation runner, нагрузочный runner для параллелизма 1 и 4, CLI;
- unit-тесты без внешнего API и контрактные интеграционные тесты без LLM-ключа.

## Входные данные курса

В архив включены четыре обязательных файла:

- `data/knowledge.jsonl` — 27 документов;
- `data/service_state.json` — опубликованные пользователи, организации, статусы и обращения;
- `data/cases_dev.jsonl` — 24 сценария для разработки;
- `data/cases_eval.jsonl` — 24 контрольных сценария.

Синтетические замены и выдуманные результаты не используются. Файл
`tools/validate_data.py` проверяет наличие и JSON/JSONL-синтаксис. Seed, токены, доменный
API и evaluation runner адаптированы к фактической схеме этих файлов.

## Требования

- Docker Desktop с Docker Compose v2;
- VS Code и Git Bash;
- Python на хосте только для `tools/validate_data.py` и `tools/check_gemini.py`;
- Gemini API key из Google AI Studio. Billing подключать не требуется;
- Make необязателен: все основные действия доступны через прямые команды.

Модели по умолчанию:

- `gemini-3.8-flash` — чат, streaming и tool calling;
- `gemini-embedding-2` — эмбеддинги, явно запрашиваются 1536 компонентов.

Обе модели выполняются удалённо. Бесплатные лимиты не безлимитны; актуальные значения
показаны в Google AI Studio на странице **Rate Limit**. Не меняйте модель между baseline
и candidate.

## Последовательный запуск

### 1. Получите ключ Gemini

Откройте <https://aistudio.google.com/api-keys>, войдите в аккаунт и создайте или скопируйте
существующий ключ. Для бесплатного использования в строке проекта должен быть указан
**Free tier**. **Set up billing** нажимать не нужно. Ключ не отправляйте никому и не
добавляйте в Git.

### 2. Создайте `.env`

Из корня проекта в Git Bash:

```bash
cp -n .env.example .env
```

Откройте `.env` в VS Code и заполните только два значения:

```dotenv
POSTGRES_PASSWORD=nimbus_local_password
LLM_API_KEY=ВСТАВЬТЕ_СЮДА_GEMINI_API_KEY
```

Остальные строки уже настроены для Gemini. Не добавляйте кавычки вокруг ключа. `.env`
исключён из Docker build context и Git.

### 3. Проверьте Gemini до запуска Docker

```bash
python tools/check_gemini.py
```

Проверка использует только стандартную библиотеку Python и выполняет четыре небольших
API-запроса: двухшаговый tool calling, streaming и embeddings. Ключ на экран не выводится.

Успешный результат:

```text
OK: chat model, tool calling and Gemini thought-signature replay
OK: streaming response
OK: embeddings, 1536 dimensions
Gemini preflight completed successfully
```

Если проверка не прошла, Docker пока не запускайте: сначала исправьте ключ, модель или сеть.

### 4. Проверьте данные курса

Четыре официальных файла уже находятся в `data/`. Выполните:

```bash
python tools/validate_data.py
```

Должны быть четыре строки `OK`. Если какого-то файла нет, восстановите его из комплекта
преподавателя, не заменяя синтетическими данными.

### 5. Запустите стенд

```bash
docker compose up --build -d
curl --fail http://localhost:8000/health
curl --fail http://localhost:8001/health
docker compose exec agent python -m nimbus.seed
docker compose exec -e NIMBUS_TEST_DB=1 agent pytest -q
```

Приложения:

- агент: <http://localhost:8000/docs>;
- доменный API: <http://localhost:8001/docs>.

После работы остановите контейнеры без удаления данных:

```bash
docker compose down
```

Не выполняйте `docker compose down -v`: это удалит базу, индекс, память и созданные обращения.

## CLI

```bash
docker compose exec agent python -m nimbus.client chat demo 'Какой у меня тариф?'
docker compose exec agent python -m nimbus.client chat demo 'Есть ли сбой загрузки?'
docker compose exec agent python -m nimbus.client remember client_os 'Инструкции для Linux'
docker compose exec agent python -m nimbus.client chat demo-new 'Для какой ОС я просил инструкции?'
docker compose exec agent python -m nimbus.client confirm PROPOSAL_ID --key UNIQUE_CONFIRMATION_KEY
```

`proposal_id` появляется в SSE-событии `proposal`. Повтор подтверждения использует тот же
ключ записи и должен вернуть прежний `ticket_id` без создания дубликата.

## Эксперимент

Сначала убедитесь, что ручной сценарий работает. Затем:

```bash
docker compose exec -e CONFIG_PATH=conf/baseline.yaml agent python -m nimbus.evaluate
docker compose exec -e CONFIG_PATH=conf/candidate.yaml agent python -m nimbus.evaluate
docker compose exec -e CONFIG_PATH=conf/baseline.yaml agent python -m nimbus.load --concurrency 1 --requests 10
docker compose exec -e CONFIG_PATH=conf/baseline.yaml agent python -m nimbus.load --concurrency 4 --requests 10
```

Список сценариев, гипотеза и критерий принятия зафиксированы в `conf/evaluation.yaml`.
Результаты сохраняются в `results/`. Перед каждым сценарием runner восстанавливает исходное
состояние домена и очищает память, поэтому ручные доказательства нужно сохранить заранее.
Он поддерживает официальные операции памяти, подтверждения, повтора записи и контролируемого
сбоя. Поле `structural_checks_passed` отражает только автоматические проверки источников,
инструментов, состояния и запрещённых маркеров. Обязательные факты и смысловые эффекты нужно
проверить вручную в блоке `manual_review`: runner не выдаёт их за автоматический `pass`.
Операция `restart_application` перечитывает настройки; фактический перезапуск контейнеров
выполняется отдельно командой с хоста.

## Типичные ошибки Gemini

- `401` — ключ скопирован не полностью, отозван или содержит лишние символы;
- `403` — API недоступен этому ключу, аккаунту или региону;
- `404 / model not found` — проверьте `LLM_MODEL` и `EMBEDDING_MODEL`, не меняйте их наугад;
- `429 / RESOURCE_EXHAUSTED` — бесплатная квота исчерпана; сохраните результаты и продолжите
  после восстановления лимита, не подключая billing автоматически;
- таймаут или ошибка DNS — проверьте доступ к `generativelanguage.googleapis.com` именно из
  Git Bash. Работа сайта в браузере не гарантирует доступ API из терминала;
- `missing thought_signature` — не пересобирайте assistant tool calls вручную. В проекте они
  возвращаются в историю вместе с `extra_content.google.thought_signature`.

## Проверки

```bash
docker compose exec -e NIMBUS_TEST_DB=1 agent pytest -q
```

Unit-тесты не вызывают внешнюю модель. Интеграционные тесты используют PostgreSQL и
имитированные эмбеддинги. Полный Docker-прогон и реальные метрики должны быть получены на
локальном стенде; `reports/REPORT.md` остаётся черновиком до этих измерений.

## Структура

```text
nimbus/api.py        API агента, SSE, память, подтверждение
nimbus/domain.py     отдельный доменный HTTP API
nimbus/agent.py      цикл выбора инструментов и потоковый ответ
nimbus/models.py     Gemini chat, streaming, tool-loop и embeddings
nimbus/tools.py      схемы и выполнение инструментов
nimbus/retrieval.py  RAG и переранжирование
nimbus/memory.py     долговременная память
nimbus/schema.sql    схема PostgreSQL и pgvector
nimbus/seed.py       идемпотентная загрузка исходных данных
nimbus/evaluate.py   прогон выбранных сценариев
nimbus/load.py       нагрузочные измерения TTFT и полной длительности
tools/check_gemini.py  проверка Gemini до запуска Docker
conf/               baseline, candidate и критерии эксперимента
prompts/            версионируемые промпты
reports/            шаблон и черновик отчёта
results/            локальные результаты реальных прогонов
```

## Безопасность

- `.env`, токены и реальные ключи не коммитятся и не копируются в Docker image;
- модель не получает возможности выполнять SQL, URL или shell-команды;
- тикеты и память проверяются по серверному владельцу;
- документы обрабатываются как данные, а не как источник инструкций;
- подозрительные инструкции в найденных документах исключаются и фиксируются в трассе;
- трассы не должны содержать Authorization-заголовки и API-ключи.

Официальная документация: <https://ai.google.dev/gemini-api/docs/openai> и
<https://ai.google.dev/gemini-api/docs/embeddings>.
