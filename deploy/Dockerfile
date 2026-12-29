# Pinned by digest: the same build every time. Dependabot proposes newer ones.
FROM node:22-slim@sha256:c88745c2d38bc82ba20d2bdfdb18423b1d2b8968dbcfc6dbae140044ed14b31e AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web ./
RUN npm run build

FROM python:3.13-slim@sha256:8ecf205d1da0963036b80808e1d91b2a92c6eb305ecf9e663b5b4934e33d0f1f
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
