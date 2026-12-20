# Build from the repository root: docker build -f apps/worker/Dockerfile .
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY packages/shared-schema/python /app/packages/shared-schema/python
RUN pip install /app/packages/shared-schema/python

COPY packages/engine /app/packages/engine
RUN pip install /app/packages/engine

COPY apps/worker /app/apps/worker
RUN pip install /app/apps/worker

CMD ["python", "-m", "worker.main"]
