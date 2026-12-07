# Per-task computer. Runs as an arbitrary UID in group 0 (OpenShift restricted-v2 SCC): nothing here needs root at runtime.
# - Playwright Chromium lives in /ms-playwright (not root's ~/.cache) and is group-0 readable/executable.
# - HOME=/home/agent is group-0 writable so any UID can write caches, .mc/ (browser driver, screenshots), work files.
# - browserd launches Chromium with --no-sandbox (no user namespaces / setuid in the pod), listening on 127.0.0.1 only.
# - All ports > 1024 (6080 noVNC, 8080 conventional preview, 9339 browser driver on loopback).
FROM ubuntu:24.04
ENV DEBIAN_FRONTEND=noninteractive HOME=/home/agent DISPLAY=:99 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright PIP_NO_CACHE_DIR=1 PYTHONUNBUFFERED=1
RUN apt-get update && apt-get install -y --no-install-recommends \
      python3 python3-pip python3-venv nodejs npm curl git ca-certificates fonts-noto-cjk procps \
      xvfb x11vnc novnc websockify supervisor libatomic1 \
 && rm -rf /var/lib/apt/lists/*
# playwright's own Chromium build (+ its apt deps) instead of the snap-only ubuntu chromium-browser package
# libatomic1 above: the node binary bundled in the playwright driver needs it and ubuntu:24.04 does not ship it
RUN pip3 install --break-system-packages playwright==1.* \
 && python3 -m playwright install --with-deps chromium \
 && rm -rf /var/lib/apt/lists/* \
 && chmod -R g=u,o+rx /ms-playwright
RUN mkdir -p /home/agent/work/.mc /opt/mc && chgrp -R 0 /home/agent && chmod -R g=u /home/agent
# the backend also uploads this file on first browser use, so an older image still works
COPY backend/app/sandbox/browserd.py /opt/mc/browserd.py
COPY sandbox/supervisord.conf /etc/supervisord.conf
WORKDIR /home/agent/work
USER 1001
EXPOSE 6080 8080
CMD ["supervisord", "-n", "-c", "/etc/supervisord.conf"]
