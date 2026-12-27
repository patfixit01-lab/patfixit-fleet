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
    # Apps that are found often, most of them also in the catalog of patfixit.sh
    _p("homarr", "Homarr", APPS, images="homarr", port=7575, data=True),
    _p("homepage", "Homepage", APPS, images="gethomepage/homepage", port=3000),
    _p("dashy", "Dashy", APPS, images="dashy", port=8080),
    _p("heimdall", "Heimdall", APPS, images="heimdall", port=80),
    _p("yacht", "Yacht", APPS, images="yacht", port=8000, power=True),
    _p("dockhand", "Dockhand", APPS, images="dockhand", port=3000, power=True),
    _p("glances", "Glances", MONITORING, images="glances", port=61208),
    _p("scrutiny", "Scrutiny", MONITORING, images="scrutiny", port=8080, path="/api/health", data=True),
    _p("cadvisor", "cAdvisor", MONITORING, images="cadvisor", port=8080, path="/healthz"),
    _p("speedtest", "Speedtest Tracker", MONITORING, NETWORK, images="speedtest-tracker", port=80, data=True),
    _p("changedetection", "changedetection.io", MONITORING, images="changedetection.io", port=5000, data=True),
    _p("filebrowser", "File Browser", APPS, images="filebrowser", port=80, path="/health", data=True),
    _p("filerise", "FileRise", APPS, images="filerise-docker filerise", port=80, data=True),
    _p("navidrome", "Navidrome", APPS, MOBILE, images="navidrome", port=4533, path="/ping", data=True),
    _p("audiobookshelf", "Audiobookshelf", APPS, MOBILE, images="audiobookshelf", port=80, path="/healthcheck",
       data=True),
    _p("emby", "Emby", APPS, MOBILE, images="embyserver emby", services="emby-server.service", port=8096, data=True),
    _p("sonarr", "Sonarr", APPS, images="sonarr", services="sonarr.service", port=8989, path="/ping", data=True),
    _p("radarr", "Radarr", APPS, images="radarr", services="radarr.service", port=7878, path="/ping", data=True),
    _p("lidarr", "Lidarr", APPS, images="lidarr", services="lidarr.service", port=8686, path="/ping", data=True),
    _p("prowlarr", "Prowlarr", APPS, images="prowlarr", services="prowlarr.service", port=9696, path="/ping",
       data=True),
    _p("bazarr", "Bazarr", APPS, images="bazarr", port=6767, data=True),
    _p("jellyseerr", "Seerr", APPS, images="jellyseerr overseerr seerr", port=5055, data=True),
    _p("qbittorrent", "qBittorrent", APPS, images="qbittorrent", port=8080, data=True),
    _p("it-tools", "IT Tools", APPS, images="it-tools", port=80),
    _p("stirling-pdf", "Stirling PDF", APPS, images="stirling-pdf s-pdf", port=8080, path="/api/v1/info/status"),
    _p("kuku-relay", "KuKu relay", SERVER, MOBILE, images="kuku-relay", port=17690, way="tcp"),
    _p("rustdesk", "RustDesk server", SERVER, MOBILE, images="rustdesk-server rustdesk-server-s6", port=21116,
       way="tcp"),
    _p("code-server", "code-server", APPS, images="code-server", services="code-server.service", port=8080,
       path="/healthz", power=True),
    _p("forgejo", "Forgejo", AUTOMATION, APPS, images="forgejo/forgejo forgejo", port=3000, path="/api/healthz",
       data=True),
    _p("node-red", "Node-RED", AUTOMATION, images="node-red", services="nodered.service", port=1880, power=True),
    _p("mosquitto", "Mosquitto", AUTOMATION, images="eclipse-mosquitto", services="mosquitto.service", port=1883,
       way="tcp"),
    _p("zigbee2mqtt", "Zigbee2MQTT", AUTOMATION, images="zigbee2mqtt", port=8080, data=True),
    _p("esphome", "ESPHome", AUTOMATION, images="esphome", port=6052, data=True),
    _p("frigate", "Frigate", SECURITY, images="frigate", port=8971, way="https", data=True),
    _p("mealie", "Mealie", APPS, images="mealie", port=9000, data=True),
    _p("bookstack", "BookStack", APPS, images="bookstack", port=80, data=True),
    _p("freshrss", "FreshRSS", APPS, images="freshrss", port=80, data=True),
    _p("vikunja", "Vikunja", APPS, images="vikunja", port=3456, data=True),
    _p("searxng", "SearXNG", APPS, images="searxng", port=8080),
    _p("open-webui", "Open WebUI", APPS, images="open-webui", port=8080, path="/health", data=True),
    _p("ollama", "Ollama", APPS, images="ollama", services="ollama.service", port=11434),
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
# Apps of patfixit.sh whose port stays on the server itself
DATABASES = ("postgres", "mariadb", "redis", "mongodb")
_WHERE = "On the server: sudo grep {} ~/patfixit/secrets/credentials.env"
# What someone needs right after the installation, by the name in the catalog of patfixit.sh. Never a password that
# belongs to one installation: Fleet doesn't know those, and says where they are.
HINTS = {
    "portainer": "Create the admin within 5 minutes after it starts. Too late, or it asks for a setup token? Press "
    "Restart, then look in Logs for the token.",
    "nginx-proxy-manager": "The first visitor creates the admin, so open it right away.",
    "termix": "Create your user on the first visit. Fleet's SSH button finds it by itself.",
    "guacamole": "User guacadmin, password GUACAMOLE_ADMIN_PASSWORD. " + _WHERE.format("GUACAMOLE_ADMIN"),
    "grafana": "User admin, password GRAFANA_ADMIN_PASSWORD. " + _WHERE.format("GRAFANA_ADMIN"),
    "duplicati": "Password DUPLICATI_PASSWORD. " + _WHERE.format("DUPLICATI_PASSWORD"),
    "stirling-pdf": "User admin, password stirling. Change it after the first login.",
    "yacht": "User admin@yacht.local, password pass. Change it at once. No longer developed: use Dockhand.",
    "filebrowser": "User admin. Its first password is in Logs. No longer developed: use FileRise.",
    "vaultwarden": "Works only over HTTPS. Put Nginx Proxy Manager or another proxy with a certificate in front of it.",
    "wazuh": "Has no page of its own. Point the Wazuh agents at this server, ports 1514 and 1515.",
    "watchtower": "Has no page. It reports new images each night at 4:00, and installs nothing by itself.",
    "kuku-relay": "Has no page. In the KuKu Remote app enter this server, port 17690 and KUKU_RELAY_KEY. "
    + _WHERE.format("KUKU_RELAY_KEY"),
    "scrutiny": "Shows disks only after you add them. On the server: sudo nano "
    "~/patfixit/data/scrutiny/docker-compose.override.yml",
    "homarr": "When it asks for the usual server address, enter the address of this server.",
    "homepage": "Has no settings page. Its files are in ~/patfixit/data/homepage/config on the server.",
    "homeassistant": "Create your user on the first visit.",
    "jellyfin": "Create your user on the first visit. Its media folder is ~/patfixit/data/jellyfin/media.",
    "uptime-kuma": "Create your user on the first visit.",
    "beszel": "Create your user on the first visit.",
    "nextcloud": "Create the admin on the first visit. SQLite is enough for a few people.",
    "immich": "Create the admin on the first visit.",
    "paperless": "Create the admin on the first visit.",
    "navidrome": "Create the admin on the first visit. Music goes to ~/patfixit/data/navidrome/music.",
    "activepieces": "Create your user on the first visit.",
    "filerise": "Create the admin on the first visit.",
    "dozzle": "Has no password. Everyone who can open it reads all logs.",
    "glances": "Has no password. Everyone who can open it sees what runs here.",
    "cadvisor": "Has no password. Everyone who can open it sees what runs here.",
    "dockhand": "Has no password until you switch one on in its settings.",
    "postgres": "User postgres, password POSTGRES_PASSWORD. " + _WHERE.format("POSTGRES_PASSWORD"),
    "mariadb": "User root, password MARIADB_ROOT_PASSWORD. " + _WHERE.format("MARIADB_ROOT"),
    "mongodb": "User admin, password MONGODB_ROOT_PASSWORD. " + _WHERE.format("MONGODB_ROOT"),
}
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
