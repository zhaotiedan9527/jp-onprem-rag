# 后端 API（FastAPI + RAG + Agent）
FROM python:3.11-slim
RUN pip install --no-cache-dir uv
WORKDIR /app
ENV UV_LINK_MODE=copy PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1
# 先只装依赖（代码改了也能复用这一层缓存）
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev
COPY rag ./rag
COPY api ./api
COPY eval ./eval
EXPOSE 8080
CMD ["uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8080"]
