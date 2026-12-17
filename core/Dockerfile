# The assistant's core: Claude Code (the brain), the bridge to the chat window, the encrypted journal, and the
# Hands hub, the network map and the guardian. Build context: the repository root.
# The same image also runs the optional lanscan helper (docker-compose.lan.yml).
FROM python:3.12-slim

RUN apt-get update \
 && apt-get install -y --no-install-recommends nodejs npm git openssh-client iputils-ping iproute2 curl ca-certificates \
      procps jq less ieee-data ethtool \
 && rm -rf /var/lib/apt/lists/* \
 && npm install -g @anthropic-ai/claude-code \
 && npm cache clean --force \
 && pip install --no-cache-dir "cryptography>=44"

RUN useradd -m -u 1000 -s /bin/bash assistant && mkdir -p /data && chown assistant:assistant /data
COPY core/app /app/app
COPY core/brain /app/brain
COPY hands /app/app/hands-agents

ENV JARVIS_DATA=/data HOME=/data/home PYTHONUNBUFFERED=1 DISABLE_AUTOUPDATER=1
USER assistant
WORKDIR /app/app
VOLUME /data
EXPOSE 8765 8789 5140
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s CMD curl -fsS http://127.0.0.1:8765/health || exit 1
CMD ["python3", "/app/app/start.py"]
