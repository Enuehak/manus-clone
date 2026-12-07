FROM node:22-bookworm-slim AS node
WORKDIR /opt
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci

FROM python:3.12-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates libatomic1 \
    && rm -rf /var/lib/apt/lists/*
COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules/npm /usr/local/lib/node_modules/npm
RUN ln -s ../lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx
COPY --from=node /opt/node_modules /opt/node_modules
COPY backend/requirements.txt backend/requirements-dev.txt /opt/
ENV PLAYWRIGHT_BROWSERS_PATH=/opt/chromium
RUN pip install --no-cache-dir -r /opt/requirements.txt -r /opt/requirements-dev.txt scikit-image==0.26.0 \
    && python -m playwright install --with-deps chromium \
    && chmod -R a+rX /opt/chromium \
    && rm -rf /var/lib/apt/lists/*
