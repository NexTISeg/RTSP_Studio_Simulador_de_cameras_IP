FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir "fastapi>=0.115,<1" "uvicorn>=0.30,<1" python-multipart "cryptography>=42"
WORKDIR /app
COPY app/ .
ENV PYTHONUNBUFFERED=1
