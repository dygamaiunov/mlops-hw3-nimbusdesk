FROM ghcr.io/astral-sh/uv:0.13.13 AS uv
FROM python:3.12.10-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PATH="/app/.venv/bin:$PATH"
WORKDIR /app
COPY --from=uv /uv /uvx /bin/
COPY pyproject.toml uv.lock README.md ./
COPY nimbus ./nimbus
COPY conf ./conf
COPY prompts ./prompts
COPY tools ./tools
COPY tests ./tests
COPY data ./data
RUN uv sync --locked && mkdir -p results
EXPOSE 8000 8001
CMD ["uvicorn", "nimbus.api:app", "--host", "0.0.0.0", "--port", "8000"]
