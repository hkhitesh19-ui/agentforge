# Build from the repository root: docker build -f apps/api/Dockerfile .
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Local packages: contract first, then the engine that depends on it.
COPY packages/shared-schema/python /app/packages/shared-schema/python
RUN pip install /app/packages/shared-schema/python

COPY packages/engine /app/packages/engine
RUN pip install /app/packages/engine

COPY apps/api /app/apps/api
RUN pip install /app/apps/api

WORKDIR /app/apps/api
EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
