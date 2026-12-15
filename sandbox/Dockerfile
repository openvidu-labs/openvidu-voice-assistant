# Jarvis' computer: Hermes Agent (task executor) with its Bot Desktop (Xvnc + Xfce +
# headed Chromium), plus Jarvis' control API, which publishes the desktop into the
# OpenVidu room as a screen share and turns voice requests into Hermes runs.
FROM nousresearch/hermes-agent:v1.0.3-desktop

USER root

COPY control/requirements.txt /opt/jarvis/requirements.txt
RUN /opt/hermes/.venv/bin/python -m venv /opt/jarvis/venv && \
    /opt/jarvis/venv/bin/pip install --no-cache-dir -r /opt/jarvis/requirements.txt

COPY hermes/config.yaml.tmpl /opt/jarvis/hermes-config.yaml.tmpl
COPY s6/cont-init.d/016-jarvis-config /etc/cont-init.d/016-jarvis-config
COPY s6/jarvis-control /etc/s6-overlay/s6-rc.d/jarvis-control
RUN touch /etc/s6-overlay/s6-rc.d/user/contents.d/jarvis-control
COPY control/jarvis_sandbox /opt/jarvis/jarvis_sandbox

# Hermes' OpenAI-compatible API server, reachable only inside the container.
ENV API_SERVER_ENABLED=true \
    API_SERVER_HOST=127.0.0.1 \
    API_SERVER_PORT=8642 \
    API_SERVER_KEY=jarvis-sandbox-loopback-only \
    JARVIS_CONTROL_PORT=8700

EXPOSE 8700
CMD ["gateway", "run"]
