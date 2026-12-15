# Priority gate in front of llama-server (see gate.py).
FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
RUN pip install "httpx>=0.28" "starlette>=0.45" "uvicorn>=0.32"
COPY gate.py /app/gate.py
WORKDIR /app
EXPOSE 8080
CMD ["uvicorn", "gate:app", "--host", "0.0.0.0", "--port", "8080", "--no-access-log"]
