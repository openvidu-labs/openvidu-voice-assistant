# Jarvis voice agent, launched by OpenVidu from agent-jarvis.yaml
# (see https://openvidu.io/latest/docs/ai/custom-agents/).
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy

RUN pip install --no-cache-dir uv==0.13.13 && \
    adduser --disabled-password --gecos "" --home /home/appuser --uid 10001 appuser

USER appuser
WORKDIR /home/appuser

COPY --chown=appuser pyproject.toml uv.lock .python-version ./
RUN uv sync --frozen --no-dev --no-install-project --python-preference only-system

COPY --chown=appuser agent.py ./
COPY --chown=appuser jarvis ./jarvis

# Models used inside the agent (VAD, end-of-turn detector) are baked into the image.
RUN .venv/bin/python agent.py download-files

CMD [".venv/bin/python", "agent.py", "start"]
