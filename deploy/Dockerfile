FROM node:22-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web ./
RUN npm run build

FROM python:3.13-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY backend/requirements.lock ./
RUN pip install --no-cache-dir --require-hashes -r requirements.lock
COPY backend/ ./
COPY --from=web /web/dist ./web
# With a name: the SSH library refuses to work for a user without one.
RUN useradd --uid 10001 --user-group --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin fleet
USER fleet
# install.sh looks for this: an image without it logs in to the database as its owner.
LABEL fleet.db-user=app
EXPOSE 7777
HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --start-interval=2s --retries=3 \
  CMD ["python", "-c", "import ssl,urllib.request as r; r.urlopen('https://127.0.0.1:7777/readyz', timeout=4, context=ssl._create_unverified_context())"]
# No proxy headers: otherwise anyone could fake the address that limits and the audit log use.
CMD ["uvicorn", "fleet.main:app", "--host", "0.0.0.0", "--port", "7777", "--no-proxy-headers", "--no-server-header", "--no-access-log", \
  "--ssl-certfile", "/run/secrets/tls_cert", "--ssl-keyfile", "/run/secrets/tls_key", "--timeout-graceful-shutdown", "10"]
