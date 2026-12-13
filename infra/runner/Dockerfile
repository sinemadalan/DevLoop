FROM mcr.microsoft.com/playwright:v1.66.0-jammy@sha256:41b22a30d6840075a1293dca2774c05b79d3fa3449459b3797c655e1c72f8904

WORKDIR /opt/template
COPY infra/runner/fallback/package.json infra/runner/fallback/package-lock.json ./
COPY templates/react-app/ /tmp/devloop-template/
COPY backend/app/engine/fixtures/event-discovery/package*.json /tmp/devloop-fixture/

RUN set -eu; \
    if [ -f /tmp/devloop-template/package.json ] || [ -f /tmp/devloop-template/package-lock.json ]; then \
      cp /tmp/devloop-template/package.json /tmp/devloop-template/package-lock.json ./; \
    fi; \
    npm ci --include=dev --cache /opt/devloop-npm-cache; \
    if ! node -e 'if (require("@playwright/test/package.json").version !== "1.66.0") process.exit(1)'; then \
      npm install --no-save --package-lock=false @playwright/test@1.66.0; \
    fi; \
    npm ci --prefix /tmp/devloop-fixture --cache /opt/devloop-npm-cache --no-audit --no-fund; \
    chmod -R a+rX /opt/devloop-npm-cache; \
    rm -rf /tmp/devloop-template /tmp/devloop-fixture; \
    ln -s /opt/template/node_modules /node_modules; \
    ln -s /tmp /opt/template/node_modules/.vite-temp; \
    groupadd --gid 10001 devloop; \
    useradd --uid 10001 --gid 10001 --no-create-home devloop; \
    mkdir /work

ENV HOME=/tmp
ENV PATH="/opt/template/node_modules/.bin:${PATH}"
USER 10001:10001
WORKDIR /work
