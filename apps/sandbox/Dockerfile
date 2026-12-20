FROM python:3.11-slim

RUN useradd --create-home --uid 10001 sandbox
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY sandbox ./sandbox

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

USER sandbox
EXPOSE 8100
CMD ["uvicorn", "sandbox.main:app", "--host", "0.0.0.0", "--port", "8100"]
