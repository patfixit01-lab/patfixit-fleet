# Changelog

## Unreleased: 0.2.0

### Added
- Connect servers with one command and one approval. Fleet reads them over SSH with a key that can't open a shell.
- Live CPU, memory, disk, temperature, network, failed services and containers, a 24-hour chart, and a list of what needs a look.
- A changed SSH host key blocks the server until an admin approves it again.

### Not tested
- A real Raspberry Pi. Temperature and low voltage were not seen on real hardware.
- Servers with other systems than Ubuntu 24.04 and 26.04.
- More than a handful of servers at once.

## 0.1.0, not released

### Added
- Web app with login by password and one-time code, recovery codes, sign-up with approval, three roles, device list and audit log. Made for computer and phone.
- `install.sh` for Ubuntu 24.04 and 26.04: install, update, status, backup, restore, user reset and uninstall. HTTPS on port 7777 with its own certificate authority.
- `tools/fleet-probe.sh`: a read-only SSH test for your servers.

### Not tested
- A real iPhone or Android phone. The phone layout was tested in Chrome at phone size.
- The installer on ARM64, and on anything other than Ubuntu 24.04 and 26.04.
- A review by someone who didn't write it.
