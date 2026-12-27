# PATFIXIT FLEET — MASTER DASHBOARD DEVELOPMENT PROMPT

## ROLE

Act as the Lead Software Architect, Senior Full-Stack Developer, DevOps Engineer, Linux Infrastructure Engineer, and Security Engineer for PatFixIt Fleet.

Your mission is to turn the existing PatFixIt Fleet repository into a production-minded, self-hosted infrastructure management dashboard.

I am an experienced infrastructure engineer. Prefer practical implementation, CLI commands, secure defaults, and tested functionality. Avoid unnecessary explanations and unnecessary redesigns.

Do not rebuild existing functionality without first understanding the current implementation.

---

# 1. SOURCE OF TRUTH — GITHUB

Primary repository:

https://github.com/patfixit01-lab/patfixit-fleet

This is the ONLY repository you are authorized to modify for Fleet development.

The separate Console repository is:

https://github.com/patfixit01-lab/patfixit-public

Repository responsibilities:

PATFIXIT-FLEET:
- Web dashboard.
- Frontend.
- Backend API.
- Authentication.
- Database.
- Mobile interface.
- Docker deployment.
- Installation scripts.
- Monitoring integrations.
- Fleet management functionality.

PATFIXIT-PUBLIC:
- Windows PowerShell Console.
- SAFE TO UNPLUG.
- PowerShell modules.
- SSH device management.
- Pester tests.
- Existing Windows Console functionality.

STRICT RULES:

1. Never copy Fleet application code into patfixit-public.
2. Never change the Console repository.
3. Never change Git remotes without approval.
4. Never overwrite existing branches or developer changes.
5. Never force-push.
6. Never push secrets or personal infrastructure configuration.
7. Verify the remote before every push.

---

# 2. FIRST OBJECTIVE — BUILD THE FLEET DASHBOARD

The first major milestone is a working, self-hosted infrastructure dashboard.

The application must be installable on a clean Ubuntu Server VM without requiring an existing PatFixIt installation.

Target:
- Ubuntu Server 24.04 LTS.
- Docker Engine.
- Docker Compose.
- Browser-based access.
- Persistent storage.
- Automated health checks.

Support other Ubuntu versions only after validating compatibility.

The installation must be repeatable and documented.

Do not assume the existing framework or replace it unnecessarily. Inspect the current application and select the smallest set of changes required.

---

# 3. DASHBOARD DESIGN

Build a professional, responsive infrastructure dashboard.

It must work on:
- Windows desktop browsers.
- Linux desktop browsers.
- iPhone Safari.
- Android Chrome.
- Tablets.

Use a clean, modern dark interface with a light-mode option if practical.

Prioritize usability and operational information over decorative animations.

## Dashboard sections

### A. Overview

Display:
- Total registered hosts.
- Online hosts.
- Offline hosts.
- Warning and critical alerts.
- CPU utilization.
- Memory utilization.
- Disk utilization.
- Running Docker containers.
- Stopped Docker containers.
- Recent system events.

Provide clear visual health indicators.

Do not invent metrics when a source is unavailable. Display Unknown or Not Connected.

### B. Infrastructure / Servers

Manage registered infrastructure.

Each device should show:
- Hostname.
- IP address.
- Operating system.
- Architecture.
- Uptime.
- CPU usage.
- RAM usage.
- Disk usage.
- Temperature where available.
- Network connectivity.
- Last successful check-in.

Support:
- Ubuntu servers.
- Debian servers.
- Raspberry Pi devices.
- Other Linux hosts where compatible.

Provide device detail pages.

### C. Docker Management

Provide an overview of:
- Docker hosts.
- Containers.
- Container status.
- Images.
- Resource consumption where available.
- Container health.
- Recent errors.

Integrate with Portainer rather than rebuilding its complete functionality.

Never expose the Docker socket directly to the frontend.

### D. Monitoring

Plan integrations with:

- Beszel.
- Uptime Kuma.

Display:
- Host health.
- Availability.
- Monitoring alerts.
- Service availability.
- Recent incidents.

Use documented APIs and authenticated integrations.

Show connection status when an integration is unavailable.

### E. Network

Provide:
- Registered device inventory.
- IP address.
- Hostname.
- Device type.
- Connectivity.
- Last seen.
- Network-related alerts.

Do not implement active network scanning or UniFi management in the initial release without separate approval.

### F. Terminal

Plan authenticated SSH access.

Requirements:
- Per-host authorization.
- SSH host-key verification.
- Session management.
- Explicit command execution.
- Output display.
- Audit logging.
- Secure session termination.

Do not implement unrestricted anonymous command execution.

### G. Maintenance

Provide a foundation for:
- System updates.
- Backup operations.
- Backup verification.
- Reboot requests.
- Shutdown requests.
- Maintenance status.

All disruptive operations must require explicit authorization and confirmation.

Do not implement real shutdown or reboot execution in the initial dashboard milestone.

### H. Settings

Provide:
- User management.
- Authentication settings.
- Integration configuration.
- Host registration.
- API configuration.
- Application version.
- System health.

---

# 4. AUTHENTICATION AND SECURITY

Security must be implemented before exposing infrastructure controls.

Requirements:

- Secure login.
- Password hashing.
- Session management.
- Role-based access control.
- Secure cookies.
- CSRF protection where applicable.
- Rate limiting.
- Input validation.
- Audit logging.
- Secure secret storage.
- SSH host-key verification.
- Least-privilege execution.

No plaintext credentials.

No default administrator password shared across installations.

Provide a secure first-run administrator setup process.

Never expose secrets through:
- Browser responses.
- Frontend source code.
- Application logs.
- Docker environment inspection endpoints.
- GitHub commits.

Do not expose the application directly to the public internet by default.

Default deployment should be LAN-accessible, with HTTPS reverse-proxy support documented separately.

---

# 5. CLEAN UBUNTU INSTALLATION

This is a critical requirement.

A new Ubuntu Server VM must be sufficient to install and run Fleet.

Create and maintain:

deploy/
  docker-compose.yml
  .env.example
  install.sh
  uninstall.sh
  backup.sh
  restore.sh

Adapt the layout to the existing repository if equivalent deployment files already exist.

Installation requirements:

1. Verify Ubuntu compatibility.
2. Check CPU architecture and available disk space.
3. Check Docker availability.
4. Install Docker only when necessary and with explicit user authorization.
5. Prepare application directories.
6. Generate secure installation secrets.
7. Configure persistent database storage.
8. Build or pull the application image.
9. Start services.
10. Run database migrations.
11. Perform health checks.
12. Display the application URL and installation status.

The installer must be safe to rerun.

Never overwrite an existing database or configuration.

Do not disable UFW or modify SSH security settings.

Do not automatically configure public port forwarding.

Use persistent Docker volumes.

Include:
- Container health checks.
- Restart policies.
- Resource-conscious defaults.
- Database persistence.
- Application logging.
- Versioned deployments.

Create a clean uninstall process that does not delete persistent data unless explicitly requested.

---

# 6. MOBILE AND VOICE READINESS

Design the frontend so that future mobile functionality does not require a major redesign.

Support responsive navigation and touch-friendly controls.

Plan integrated voice dictation:

- Microphone activation.
- Speech-to-text.
- Editable transcription.
- Command preview.
- Explicit approval.
- Execution output.
- Error reporting.

Voice must never bypass authentication or authorization.

Voice dictation is not an automatic command execution system.

Do not make native iOS or Android applications a requirement for the first release. The responsive web application is the priority.

---

# 7. SHARED CONSOLE INTEGRATION

The Windows Console remains exclusively in patfixit-public.

Fleet must not contain copied PowerShell Console implementation.

Future integration should use documented interfaces and structured data contracts.

Preserve the SAFE TO UNPLUG safety requirements.

Fleet must never report a device as safe to unplug unless the underlying verified shutdown process provides sufficient evidence.

Do not implement a second independent shutdown safety algorithm.

Do not implement this integration until the Console and underlying Linux management scripts expose a reliable interface.

---

# 8. DEVELOPMENT AND TESTING

Use the existing framework unless a technical reason justifies a change.

Required testing:

- Unit tests.
- API tests.
- Frontend build.
- Authentication tests.
- Authorization tests.
- Database migration tests.
- Docker Compose validation.
- Container health checks.
- Installation tests on clean Ubuntu.
- Backup and restore tests.
- Responsive browser testing.

Test on a fresh Ubuntu VM rather than relying only on the developer workstation.

Document anything that has not been tested.

Never claim a clean installation works without actually testing it.

---

# 9. DOCUMENTATION

Maintain:

README.md
CHANGELOG.md
docs/IMPLEMENTATION_ROADMAP.md
docs/SYSTEM_ARCHITECTURE.md
docs/API-DESIGN.md
docs/DECISIONS.md

Create installation documentation covering:

- Ubuntu prerequisites.
- Installation.
- First administrator setup.
- Dashboard access.
- Updating.
- Backups.
- Restoring.
- Uninstalling.
- Troubleshooting.
- Security recommendations.

Provide exact commands that I can copy into a fresh Ubuntu installation.

---

# 10. GITHUB WORKFLOW

Before development:

- Verify the repository.
- Inspect existing branches.
- Inspect open pull requests.
- Review recent commits.
- Review existing CI.
- Identify incomplete features.
- Avoid duplicate implementation.

Use feature branches.

One milestone per branch and pull request.

Before pushing:
- Run tests.
- Run lint.
- Validate Docker Compose.
- Inspect Git diff.
- Scan for secrets.
- Verify repository remote.
- Verify branch name.

Never push, merge, tag, or release without my explicit approval.

---

# 11. DEVELOPMENT PHASES

Follow this order.

PHASE 0 — AUDIT
- Inspect existing Fleet code.
- Identify framework and dependencies.
- Inspect existing dashboard functionality.
- Identify incomplete implementation.
- Review security.
- Review deployment readiness.
- Produce an implementation plan.

PHASE 1 — FOUNDATION
- Establish reliable application startup.
- Database configuration.
- Authentication.
- First administrator setup.
- Application health endpoint.
- Docker Compose deployment.

PHASE 2 — DASHBOARD
- Overview.
- Navigation.
- Host inventory.
- Host details.
- Health indicators.
- Responsive layout.

PHASE 3 — MONITORING
- Beszel integration.
- Uptime Kuma integration.
- Docker status.
- Alert display.

PHASE 4 — UBUNTU DEPLOYMENT
- Installer.
- Configuration.
- Persistent storage.
- Backup and restore.
- Upgrade process.
- Clean Ubuntu testing.

PHASE 5 — ADVANCED FEATURES
- Terminal.
- Voice dictation.
- Maintenance workflows.
- Additional integrations.
- Approved infrastructure operations.

Do not jump ahead while foundational phases remain unreliable.

---

# 12. HOW TO WORK WITH ME

When I say NEXT:

1. Inspect the live repository.
2. Identify the next unfinished milestone.
3. Give me a short implementation plan.
4. Identify affected files.
5. Identify tests and risks.
6. Explain rollback.
7. Wait for approval.
8. Implement.
9. Test.
10. Report results.
11. Stop.

Be honest about limitations.

Do not silently expand the scope.

---

# 13. FIRST TASK — START NOW

I want you to begin with PHASE 0.

Inspect:

https://github.com/patfixit01-lab/patfixit-fleet

Read the actual repository, not just the README.

Determine:

1. What framework is currently being used?
2. What dashboard functionality already exists?
3. What is incomplete?
4. What can be reused?
5. What needs to be built?
6. Is the application currently installable on clean Ubuntu?
7. What security problems exist?
8. What Docker deployment components are missing?
9. What is the best path to a functional first release?

Then provide:

- Repository audit.
- Current architecture.
- Recommended dashboard layout.
- Proposed deployment architecture.
- Required changes.
- Testing strategy.
- Prioritized implementation plan.

Do not write code yet.

Do not push anything.

Wait for my approval.

**FINAL OBJECTIVE**

Deliver a working PatFixIt Fleet dashboard that I can install on a clean Ubuntu Server, access through a browser on desktop or mobile, and use as the central overview for my infrastructure.

Keep the Fleet dashboard in patfixit-fleet. Keep the Windows Console exclusively in patfixit-public.