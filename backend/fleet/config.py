"""Settings. Secrets come from files, so they never show in 'docker inspect' or a process list."""
import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path


def _secret(name: str) -> str:
    path = os.environ.get(f"{name}_FILE")
    if not path:
        raise RuntimeError(f"{name}_FILE is not set")
    value = Path(path).read_text(encoding="utf-8").strip()
    if not value:
        raise RuntimeError(f"{name}_FILE is empty")
    return value


@dataclass(frozen=True)
class Settings:
    database_url: str
    master_key: str
    allowed_hosts: tuple[str, ...]  # Host header values this server answers to
    web_dir: Path
    tls_cert: Path
    poll: bool


@lru_cache
def get_settings() -> Settings:
    url = os.environ.get("FLEET_DATABASE_URL")
    if not url:
        host, name = os.environ.get("FLEET_DB_HOST", "db"), os.environ.get("FLEET_DB_NAME", "fleet")
        user = os.environ.get("FLEET_DB_USER", "fleet")  # the app is fleet_app, the database update is the owner
        url = f"postgresql+psycopg://{user}:{_secret('FLEET_DB_PASSWORD')}@{host}/{name}"
    hosts = tuple(h.strip().lower() for h in os.environ.get("FLEET_ALLOWED_HOSTS", "").split(",") if h.strip())
    if not hosts:
        raise RuntimeError("FLEET_ALLOWED_HOSTS is not set")
    return Settings(url, _secret("FLEET_MASTER_KEY"), hosts, Path(os.environ.get("FLEET_WEB_DIR", "/app/web")),
                    Path(os.environ.get("FLEET_TLS_CERT_FILE", "/run/secrets/tls_cert")),
                    os.environ.get("FLEET_POLL", "on") != "off")
