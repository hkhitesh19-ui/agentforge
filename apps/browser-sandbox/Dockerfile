FROM mcr.microsoft.com/playwright/python:v1.50.0-noble

WORKDIR /app
RUN pip install --no-cache-dir "playwright==1.50.0" "fastapi<1,>=0.115" "uvicorn[standard]<1,>=0.30" "pydantic<3,>=2.8"

COPY main.py /app/main.py

EXPOSE 8150
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8150"]
