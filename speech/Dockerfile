# Jarvis' local speech service: faster-whisper (STT) and Kokoro (TTS) on the GPU behind
# OpenAI-compatible endpoints. CUDA comes from NVIDIA's pip wheels; the host only needs
# the driver and the NVIDIA Container Toolkit.
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 HF_HOME=/cache/huggingface \
    CUDA_CACHE_PATH=/cache/cuda CUDA_CACHE_MAXSIZE=4294967296

COPY requirements.txt /app/requirements.txt
# kokoro-onnx pulls the CPU onnxruntime, which would shadow the GPU build.
RUN pip install -r /app/requirements.txt && \
    pip uninstall -y onnxruntime && \
    pip install --force-reinstall --no-deps "onnxruntime-gpu==1.22.*"

COPY server.py /app/server.py
COPY entrypoint.sh /app/entrypoint.sh
WORKDIR /app
EXPOSE 8000
ENTRYPOINT ["/app/entrypoint.sh"]
