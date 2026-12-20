FROM python:3.11-slim

RUN useradd --create-home --uid 10002 orders
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY order_service ./order_service

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    ORDER_DB_PATH=/app/data/orders.db
RUN mkdir -p /app/data && chown -R orders:orders /app/data && chmod -R a+rX /app

USER orders
EXPOSE 8200
CMD ["uvicorn", "order_service.main:app", "--host", "0.0.0.0", "--port", "8200"]
