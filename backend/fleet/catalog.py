"""Products that Fleet recognizes, the modules they belong to, and what checking or connecting them takes.

A name in this list never means that Fleet may manage the app. It only says what it is.
"""

import re
from dataclasses import dataclass

SERVER, SECURITY, BACKUP, NETWORK, APPS, VIRTUAL, MONITORING, AUTOMATION, MOBILE = MODULES = (
    "Server Management",
    "Security Operations",
    "Backup and Disaster Recovery",
    "Network Operations",
    "Application Management",
    "Virtualization",
    "Monitoring",
    "Automation",
    "Mobile Operations",
)


@dataclass(frozen=True)
class Product:
    key: str
    name: str
    modules: tuple[str, ...]
    images: tuple[str, ...] = ()  # the end of the image name, from a slash on
    services: tuple[str, ...] = ()  # names of services outside Docker, in small letters
    port: int = 0  # inside the container
    path: str = "/"  # an address that answers without a password
    way: str = "http"  # http, https or tcp: how to see that it is alive
    api: str = ""  # what a later connection to its API would need
    data: bool = False  # holds data that is worth a backup
    power: bool = False  # whoever gets in can control servers or read secrets


def _p(key: str, name: str, *modules: str, images: str = "", services: str = "", **more: object) -> Product:
    return Product(key, name, modules, tuple(images.split()), tuple(services.split()), **more)  # type: ignore[arg-type]


PRODUCTS = (
    # Security
    _p(
        "wazuh",
        "Wazuh",
        SECURITY,
        MONITORING,
        images="wazuh-dashboard wazuh-manager wazuh-indexer",
        services="wazuh-manager.service wazuh-dashboard.service wazuhsvc",
        port=5601,
        way="https",
        api="an API user with the role readonly",
        data=True,
    ),
    _p(
        "crowdsec",
        "CrowdSec",
        SECURITY,
        images="crowdsec",
        services="crowdsec.service crowdsec",
        port=8080,
        way="tcp",
        api="a bouncer key, which can only read decisions",
    ),
    _p(
        "vaultwarden",
        "Vaultwarden",
        SECURITY,
        APPS,
        images="vaultwarden/server vaultwarden",
        port=80,
        path="/alive",
        data=True,
        power=True,
    ),
    _p(
        "authentik",
        "authentik",
        SECURITY,
        images="goauthentik/server",
        port=9000,
        path="/-/health/live/",
        api="a token of a service account that can only read",
        data=True,
        power=True,
    ),
    _p("authelia", "Authelia", SECURITY, images="authelia", port=9091, path="/api/health", power=True),
    _p(
        "graylog",
        "Graylog",
        SECURITY,
        MONITORING,
        images="graylog",
        services="graylog-server.service",
        port=9000,
        api="an access token of a user with the role Reader",
        data=True,
    ),
    # Backup
    _p(
        "duplicati",
        "Duplicati",
        BACKUP,
        images="duplicati",
        services="duplicati.service duplicati",
        port=8200,
        api="its password, which can also change backups",
        power=True,
    ),
    _p("kopia", "Kopia", BACKUP, images="kopia", port=51515, way="tcp", power=True),
    _p("backrest", "Backrest", BACKUP, images="backrest", port=9898, power=True),
    _p("borgmatic", "borgmatic", BACKUP, images="borgmatic"),
    _p(
        "pbs",
        "Proxmox Backup Server",
        BACKUP,
        VIRTUAL,
        services="proxmox-backup-proxy.service",
        port=8007,
        way="https",
        api="an API token with the role DatastoreAudit",
        power=True,
    ),
    _p(
        "veeam",
        "Veeam Backup & Replication",
        BACKUP,
        services="veeambackupsvc",
        port=9392,
        way="tcp",
        api="a user with the role Veeam Backup Viewer",
        power=True,
    ),
    _p(
        "syncthing",
        "Syncthing",
        BACKUP,
        APPS,
        images="syncthing",
        services="syncthing.service",
        port=8384,
        path="/rest/noauth/health",
        api="its API key, which can also change settings",
        data=True,
    ),
    _p(
        "minio",
        "MinIO",
        BACKUP,
        APPS,
        images="minio/minio",
        services="minio.service",
        port=9000,
        path="/minio/health/live",
        data=True,
    ),
    # Network
    _p(
        "npm",
        "Nginx Proxy Manager",
        NETWORK,
        SECURITY,
        images="nginx-proxy-manager",
        port=81,
        api="a user that may only view",
        data=True,
        power=True,
    ),
    _p("traefik", "Traefik", NETWORK, images="traefik", port=80),
    _p("caddy", "Caddy", NETWORK, images="caddy", services="caddy.service", port=80),
    _p(
        "pihole",
        "Pi-hole",
        NETWORK,
        SECURITY,
        images="pihole/pihole",
        services="pihole-ftl.service",
        port=80,
        path="/admin/",
        api="an app password",
    ),
    _p(
        "adguard",
        "AdGuard Home",
        NETWORK,
        SECURITY,
        images="adguardhome",
        services="adguardhome.service",
        port=3000,
        api="its user and password, which can also change settings",
    ),
    _p(
        "unifi",
        "UniFi Network",
        NETWORK,
        images="unifi unifi-network-application unifi-controller",
        services="unifi.service",
        port=8443,
        way="https",
        api="an API key of a user that may only view",
        power=True,
    ),
    _p("netbox", "NetBox", NETWORK, SERVER, images="netbox", port=8080, api="a read-only token", data=True),
    _p("cloudflared", "Cloudflare Tunnel", NETWORK, images="cloudflared", services="cloudflared.service cloudflared"),
    _p("tailscale", "Tailscale", NETWORK, MOBILE, images="tailscale", services="tailscaled.service tailscale"),
    _p("wgeasy", "WireGuard Easy", NETWORK, MOBILE, images="wg-easy", port=51821, power=True),
    # Virtualization
    _p(
        "proxmox",
        "Proxmox VE",
        VIRTUAL,
        SERVER,
        services="pveproxy.service",
        port=8006,
        way="https",
        api="an API token with the role PVEAuditor",
        power=True,
    ),
    _p(
        "portainer",
        "Portainer",
        APPS,
        VIRTUAL,
        images="portainer-ce portainer-ee",
        port=9000,
        path="/api/status",
        api="an access token. It has all rights of its user",
        power=True,
    ),
    _p("dockge", "Dockge", APPS, images="dockge", port=5001, power=True),
    _p(
        "komodo",
        "Komodo",
        APPS,
        AUTOMATION,
        images="komodo-core",
        port=9120,
        api="an API key with read rights",
        power=True,
    ),
    # Monitoring
    _p(
        "uptime-kuma",
        "Uptime Kuma",
        MONITORING,
        images="uptime-kuma",
        port=3001,
        api="an API key for its metrics",
        data=True,
    ),
    _p(
        "beszel",
        "Beszel",
        MONITORING,
        images="beszel/beszel beszel",
        port=8090,
        path="/api/health",
        api="a user with the role readonly",
        data=True,
    ),
    _p(
        "grafana",
        "Grafana",
        MONITORING,
        images="grafana grafana-oss grafana-enterprise",
        services="grafana-server.service grafana",
        port=3000,
        path="/api/health",
        api="a service account token with the role Viewer",
        data=True,
    ),
    _p(
        "prometheus",
        "Prometheus",
        MONITORING,
        images="prom/prometheus prometheus",
        services="prometheus.service",
        port=9090,
        path="/-/healthy",
        api="nothing: it has no login of its own",
        data=True,
    ),
    _p("netdata", "Netdata", MONITORING, images="netdata", services="netdata.service", port=19999, path="/api/v1/info"),
    _p(
        "zabbix",
        "Zabbix",
        MONITORING,
        images="zabbix-web-nginx-pgsql zabbix-web-nginx-mysql zabbix-server-pgsql",
        services="zabbix-server.service",
        port=8080,
        api="an API token of a user that may only read",
        data=True,
    ),
    _p("dozzle", "Dozzle", MONITORING, images="dozzle", port=8080, path="/healthcheck"),
    _p("loki", "Loki", MONITORING, images="loki", port=3100, path="/ready", data=True),
    _p(
        "influxdb",
        "InfluxDB",
        MONITORING,
        images="influxdb",
        services="influxdb.service",
        port=8086,
        path="/health",
        api="a read token for one bucket",
        data=True,
    ),
    # Automation
    _p("n8n", "n8n", AUTOMATION, images="n8n", port=5678, path="/healthz", api="an API key", data=True, power=True),
    _p("activepieces", "Activepieces", AUTOMATION, images="activepieces", port=80, data=True, power=True),
    _p(
        "semaphore",
        "Semaphore",
        AUTOMATION,
        images="semaphore",
        port=3000,
        path="/api/ping",
        api="an API token",
        data=True,
        power=True,
    ),
    _p(
        "home-assistant",
        "Home Assistant",
        AUTOMATION,
        MOBILE,
        images="home-assistant homeassistant",
        services="home-assistant.service",
        port=8123,
        api="a long-lived token. It has all rights of its user",
        data=True,
    ),
    _p("watchtower", "Watchtower", AUTOMATION, images="watchtower"),
    _p("ntfy", "ntfy", AUTOMATION, MOBILE, images="ntfy", services="ntfy.service", port=80, path="/v1/health"),
    _p(
        "gitea",
        "Gitea",
        AUTOMATION,
        APPS,
        images="gitea",
        services="gitea.service",
        port=3000,
        path="/api/healthz",
        api="a token with read rights",
        data=True,
    ),
    _p("runner", "GitHub Actions runner", AUTOMATION, images="actions-runner github-runner"),
    # Remote access
    _p("guacamole", "Guacamole", SERVER, MOBILE, images="guacamole", port=8080, data=True, power=True),
    _p("termix", "Termix", SERVER, MOBILE, images="termix", port=8080, data=True, power=True),
    _p(
        "meshcentral",
        "MeshCentral",
        SERVER,
        MOBILE,
        images="meshcentral",
        services="meshcentral.service meshcentral",
        port=443,
        way="https",
        data=True,
        power=True,
    ),
    _p("cockpit", "Cockpit", SERVER, services="cockpit.service", port=9090, way="https", power=True),
    # Storage
    _p("nextcloud", "Nextcloud", APPS, MOBILE, images="nextcloud", port=80, path="/status.php", data=True),
    _p("omv", "OpenMediaVault", SERVER, BACKUP, services="openmediavault-engined.service", power=True),
    _p("samba", "File shares (Samba)", SERVER, services="smbd.service smb.service", port=445, way="tcp", data=True),
    # Apps
    _p(
        "jellyfin",
        "Jellyfin",
        APPS,
        MOBILE,
        images="jellyfin",
        services="jellyfin.service jellyfinserver",
        port=8096,
        path="/health",
        api="an API key. It has all rights",
        data=True,
    ),
    _p(
        "plex",
        "Plex",
        APPS,
        MOBILE,
        images="plex pms-docker",
        services="plexmediaserver.service",
        port=32400,
        path="/identity",
        data=True,
    ),
    _p("immich", "Immich", APPS, MOBILE, images="immich-server", port=2283, path="/api/server/ping", data=True),
    _p("paperless", "Paperless-ngx", APPS, images="paperless-ngx", port=8000, data=True),
    _p("iis", "Windows web server (IIS)", APPS, services="w3svc", port=80),
    _p("nginx", "nginx", APPS, NETWORK, images="nginx", services="nginx.service nginx", port=80),
    _p("apache", "Apache", APPS, images="httpd", services="apache2.service httpd.service", port=80),
    # Databases
    _p("postgres", "PostgreSQL", APPS, images="postgres pgvector", port=5432, way="tcp", data=True, power=True),
    _p(
        "mariadb",
        "MariaDB or MySQL",
        APPS,
        images="mariadb mysql",
        services="mariadb.service mysql.service mysql",
        port=3306,
        way="tcp",
        data=True,
        power=True,
    ),
    _p(
        "mssql",
        "SQL Server",
        APPS,
        images="mssql/server",
        services="mssqlserver mssql-server.service",
        port=1433,
        way="tcp",
        data=True,
        power=True,
    ),
    _p(
        "mongodb",
        "MongoDB",
        APPS,
        images="mongo",
        services="mongod.service mongodb",
        port=27017,
        way="tcp",
        data=True,
        power=True,
    ),
    _p(
        "redis",
        "Redis or Valkey",
        APPS,
        images="redis valkey",
        services="redis-server.service redis.service",
        port=6379,
        way="tcp",
        power=True,
    ),
)
BY_KEY = {p.key: p for p in PRODUCTS}
_IMAGES = {i: p for p in PRODUCTS for i in p.images}
_SERVICES = {s: p for p in PRODUCTS for s in p.services}


def split_image(image: str) -> tuple[str, str]:
    """The name without registry noise, and the version when the tag says one."""
    image = image.split("@")[0].lower()
    name, _, tag = image.rpartition(":")
    if not name or "/" in tag:
        name, tag = image, ""
    return name, tag if re.match(r"v?\d", tag) else ""


def product_of(kind: str, name: str, image: str = "") -> Product | None:
    if kind == "service":
        name = name.lower()
        if name.startswith(("postgresql", "mssql$")):
            return BY_KEY["postgres" if name[0] == "p" else "mssql"]
        return _SERVICES.get(name)
    if kind != "container":
        return None
    parts = split_image(image)[0].split("/")
    return _IMAGES.get("/".join(parts[-2:])) or _IMAGES.get(parts[-1])
