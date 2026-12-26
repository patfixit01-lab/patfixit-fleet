# Fleet on your phone, from anywhere, with Twingate

The connector only makes connections to the outside. Your router needs no open port, and Fleet needs no change. Replace `192.0.2.10` with Fleet's address.

## 1. Start the connector

Use a machine in Fleet's network that is always on. It needs Docker.

1. In the Twingate Admin Console, add a Remote Network and a Connector, and generate its tokens. Each connector needs its own.
2. On that machine:

```bash
curl -k https://192.0.2.10:7777/healthz   # has to answer {"status":"ok"}
git clone https://github.com/patfixit01-lab/patfixit-fleet.git ~/patfixit-fleet
cd ~/patfixit-fleet/deploy/twingate
(umask 077; nano .env)
```

3. Put this into `.env`, without quotes:

```text
TWINGATE_NETWORK=your-network-name
TWINGATE_ACCESS_TOKEN=...
TWINGATE_REFRESH_TOKEN=...
```

4. Start it:

```bash
docker compose up -d
docker compose logs --tail 20
```

## 2. Add Fleet as a Resource

| Setting | Value |
|---|---|
| Address | `192.0.2.10`. Not a name, because Fleet answers to its own address only |
| Ports | TCP `7777`. UDP and ICMP off |
| Access | A group with only the people who use Fleet |

Without the port limit, the whole machine is reachable. Switch on two-factor login in Twingate as well.

## 3. Set up the phone

1. Install the Twingate app and log in.
2. [Trust Fleet's certificate](UBUNTU-INSTALLATION.md#trust-the-certificate-on-a-phone).
3. Switch Wi-Fi off and open `https://192.0.2.10:7777`.
4. Add it to the home screen.

## Good to know

- Fleet sees the connector's address, not the phone's. It is in the audit log, and everyone who comes this way shares one limit: 20 failed logins mean 15 minutes of waiting.
- When the connector is off, Fleet can't be reached from outside. Alerts still arrive.
- Don't publish Fleet through a reverse proxy or a tunnel to the internet as well.
- **Not tested yet** with a real Twingate network.
