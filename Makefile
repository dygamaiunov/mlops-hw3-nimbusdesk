.PHONY: env check-llm up down clean health seed test eval load release-check
CONFIG ?= baseline
CONCURRENCY ?= 1

env:
	@test -f .env || cp .env.example .env
	@echo "Set LLM_API_KEY and POSTGRES_PASSWORD in .env"

check-llm:
	python tools/check_gemini.py

up:
	docker compose up --build -d

down:
	docker compose down

clean:
	docker compose down -v

health:
	curl --fail http://localhost:8000/health
	curl --fail http://localhost:8001/health

seed:
	docker compose exec agent python -m nimbus.seed

test:
	docker compose exec -e NIMBUS_TEST_DB=1 agent pytest -q

release-check: test

eval:
	docker compose exec -e CONFIG_PATH=conf/$(CONFIG).yaml agent python -m nimbus.evaluate

load:
	docker compose exec -e CONFIG_PATH=conf/$(CONFIG).yaml agent python -m nimbus.load --concurrency $(CONCURRENCY) --requests 10
