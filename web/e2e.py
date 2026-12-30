"""Goes through the whole web app in a real browser.
Usage: python e2e.py URL SETUP_CODE SCREENSHOT_FOLDER [--join]
With --join it also connects THIS machine to Fleet, with the real command. Needs sudo and an SSH server.
"""
import re
import subprocess
import sys
import time

import pexpect
import pyotp
from playwright.sync_api import expect, sync_playwright

url, setup_code, shots = sys.argv[1:4]
PASSWORD = "correct horse battery"
problems: list[str] = []
secrets: dict[str, str] = {}


def watch(page):
    # Chrome runs on the server here. It drops a request when Docker adds or removes a network, and the page asks again.
    fine = ("status of 4", "net::ERR_NETWORK_CHANGED")
    page.on("console", lambda m: problems.append(m.text)
            if m.type == "error" and not any(f in m.text for f in fine) else None)
    page.on("pageerror", lambda e: problems.append(str(e)))


def no_sideways_scroll(page, name):
    page.wait_for_timeout(250)
    page.screenshot(path=f"{shots}/{name}.png", full_page=True)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), f"{name} scrolls sideways"


def enroll(page, offset=-1):
    page.get_by_text("Type it in by hand").click()
    secret = page.locator("details pre").inner_text().replace(" ", "")
    assert page.locator("img.qr").evaluate("i => i.naturalWidth") > 100, "the QR code is not shown"
    page.get_by_label("Code from your app").fill(pyotp.TOTP(secret).at(time.time() + 30 * offset))
    page.get_by_role("button", name="Log in").click()
    expect(page.get_by_role("heading", name="Save your recovery codes")).to_be_visible()
    codes = page.locator(".codes li").all_inner_texts()
    assert len(codes) == 10
    return secret, codes


def password_login(page, name, password=PASSWORD):
    page.get_by_label("User name").fill(name)
    page.get_by_label("Password", exact=True).fill(password)
    page.get_by_role("button", name="Continue").click()


def act(page, button, confirm, status="Done", seconds=60):
    page.get_by_role("button", name=button, exact=True).click()
    confirm_it(page, confirm)
    expect(page.locator(".live strong").first).to_contain_text(confirm)
    state = page.locator(".live .state")
    try:
        expect(state).to_have_text(re.compile("Done|Failed|Not known"), timeout=seconds * 1000)
    finally:
        print(f"--- {button}\n{page.locator('.live').inner_text()}")
    expect(state).to_have_text(status)


def confirm_it(page, button):
    """Risky actions ask for a new code when the last one is older than 5 minutes."""
    dialog = page.get_by_role("dialog")
    dialog.get_by_role("button", name=button, exact=True).click()
    code = dialog.get_by_label("New code from your authenticator app")
    for _ in range(50):
        if not dialog.count():
            return
        if code.count():
            code.fill(pyotp.TOTP(secrets["boss"]).now())
            dialog.get_by_role("button", name=button, exact=True).click()
            break
        page.wait_for_timeout(100)
    expect(dialog).to_have_count(0)


def code_is_old():
    """As if the last one-time code of everyone was typed a while ago."""
    subprocess.run(["sudo", "docker", "exec", "patfixit-fleet-db-1", "psql", "-U", "fleet", "-d", "fleet", "-qc",
                    "UPDATE sessions SET code_at = now() - interval '6 minutes'"], check=True)


def type_command(page, line):
    page.get_by_label("Command", exact=True).fill(line)
    page.get_by_role("button", name="Run", exact=True).click()


def command_center(page):
    """The command line, and everything that runs, with an app in Docker and one outside it."""
    page.get_by_role("link", name="Command center").click()
    page.get_by_role("link", name="Phone", exact=True).click()
    expect(page.locator(".phone")).to_contain_text("patfixit-fleet-app-1", timeout=30000)
    no_sideways_scroll(page, "15-phone")
    page.get_by_role("link", name="Command line", exact=True).click()
    answer = page.locator(".console article").first
    type_command(page, "docker ps")
    expect(answer.locator("pre")).to_contain_text("patfixit-fleet-app-1", timeout=30000)
    type_command(page, "docker inspect patfixit-fleet-db-1")
    expect(answer.locator("pre")).to_contain_text("Mounts:", timeout=30000)
    assert "POSTGRES" not in answer.inner_text(), "environment variables are shown"
    type_command(page, "docker logs --tail 5 patfixit_it-tools; id")
    expect(answer).to_contain_text("doesn't run this command")
    type_command(page, "systemctl stop ssh")
    confirm_it(page, "Stop service")
    expect(page.locator(".live")).to_contain_text("needs this service", timeout=30000)
    type_command(page, "docker restart patfixit_it-tools")
    confirm_it(page, "Restart")
    expect(page.locator(".live strong").first).to_contain_text("patfixit_it-tools")
    expect(page.locator(".live .state")).to_have_text("Done", timeout=60000)
    page.get_by_role("link", name="Apps", exact=True).click()
    # Nobody told Fleet about this app. It finds it by itself.
    app = page.locator(".containers > li", has_text="fleet-test-app")
    expect(app).to_be_visible(timeout=60000)
    expect(app).to_contain_text("Port 8099")
    app.get_by_role("button", name="Logs of").click()
    expect(app.locator(".logs pre")).to_contain_text("Serving HTTP", timeout=30000)
    no_sideways_scroll(page, "17-all-apps")
    app.get_by_role("button", name="Stop service").click()
    confirm_it(page, "Stop service")
    expect(page.locator(".live strong").first).to_contain_text("Stop service")
    expect(page.locator(".live .state")).to_have_text("Done", timeout=60000)
    expect(app).to_have_count(0, timeout=60000)
    page.get_by_role("link", name="Servers", exact=True).click()
    page.locator(".host").click()
    page.get_by_role("button", name="Show all services").click()
    page.get_by_label("Search services").fill("fleet-test-app")
    act(page, "Start service fleet-test-app.service", "Start service")


def several_apps(page):
    """Two apps in one go. One of them listens on the server only, and is opened to the network."""
    page.get_by_role("link", name="Command center").click()
    page.get_by_role("link", name="Install apps").click()
    for name in ("dozzle", "ntfy"):
        page.get_by_label("Search the catalog").fill(name)
        page.locator(".catalog label", has_text=name).click()
    page.get_by_label("Search the catalog").fill("")
    no_sideways_scroll(page, "23-install")
    install = page.get_by_role("button", name=re.compile("Install 2 apps"))
    install.click()
    code = page.locator("form:has(.catalog)").get_by_label("New code from your authenticator app")
    for later in (0, 30):
        page.wait_for_timeout(1500)
        if code.count():
            code.fill(pyotp.TOTP(secrets["boss"]).at(time.time() + later))
            install.click()
    try:
        expect(page.get_by_role("heading", name="2 of 2 installed")).to_be_visible(timeout=600000)
    finally:
        no_sideways_scroll(page, "24-installed")
    page.get_by_role("link", name="Open the apps").click()
    app = page.locator(".containers > li", has_text="patfixit_dozzle,")
    app.get_by_role("button", name="Open to the network").click(timeout=60000)
    confirm_it(page, "Open to the network")
    expect(page.locator(".live strong").first).to_contain_text("Open to the network")
    expect(page.locator(".live .state")).to_have_text("Done", timeout=120000)
    link = app.get_by_role("link", name="Open")
    expect(link).to_be_visible(timeout=60000)
    assert page.request.get(link.get_attribute("href")).ok, "Dozzle doesn't answer from the network"
    no_sideways_scroll(page, "25-opened")
    # Two apps with one click. The second one waits for the first.
    for name in ("patfixit_dozzle", "patfixit_ntfy"):
        page.get_by_label(re.compile(f"Choose {name} on")).check()
    chosen = page.get_by_label("Chosen apps")
    chosen.get_by_role("button", name="Restart 2").click()
    confirm_it(page, "Restart")
    expect(chosen).to_contain_text("2 of 2 done", timeout=120000)
    no_sideways_scroll(page, "30-several")
    chosen.get_by_role("button", name="Close").click()
    page.get_by_role("link", name="Manage servers").click()
    expect(page.get_by_role("button", name="Install system updates")).to_be_visible()
    act(page, "Check for system updates", "Check for system updates", seconds=300)
    no_sideways_scroll(page, "26-manage")
    page.get_by_role("link", name="Servers", exact=True).click()
    page.locator(".host").click()


def details_and_fix(page):
    """Everything about one container on one page. Then a container that broke is restarted, and Fleet says that it is fixed."""
    page.get_by_role("link", name="Command center").click()
    page.locator(".containers > li", has_text="patfixit_dozzle,").get_by_role("link", name="Details").click()
    expect(page.get_by_role("heading", name="Dozzle")).to_be_visible()
    try:
        expect(page.locator(".facts")).to_contain_text("Running for", timeout=30000)
    except AssertionError:
        print("PAGE", page.locator("main").inner_text())
        ask = '{"do": "container", "target": "patfixit_dozzle", "lines": 5}'
        r = subprocess.run(f"time (echo '{ask}' | sudo /usr/local/lib/patfixit-fleet/act)", shell=True, text=True,
                           executable="/bin/bash", capture_output=True)
        print("SERVER", r.stdout, r.stderr)
        raise
    expect(page.locator(".logs pre")).to_contain_text("20")  # log lines with a time
    for tab, text in (("System", "ActiveState: active"), ("What happened", "start"), ("Processes", "dozzle")):
        page.get_by_role("tab", name=tab).click()
        expect(page.locator(".logs")).to_contain_text(text)
        no_sideways_scroll(page, f"27-details-{tab.split()[-1].lower()}")
    act(page, "Remove", "Remove", seconds=120)
    expect(page.get_by_text("isn't on the server any more")).to_be_visible(timeout=60000)
    once = "[ -e /tmp/x ] || { touch /tmp/x; echo broken; exit 3; }; echo good again; sleep 900"
    subprocess.run(["sudo", "docker", "run", "-d", "--name", "fleet-broken", "alpine", "sh", "-c", once], check=True)
    page.get_by_role("link", name="Overview").click()
    page.get_by_role("link", name="Fix: Container fleet-broken").click(timeout=90000)
    page.get_by_role("button", name="Fix it").click()
    confirm_it(page, "Restart")
    expect(page.locator(".notice.good")).to_contain_text("Fixed.", timeout=120000)
    expect(page.locator(".logs pre")).to_contain_text("good again", timeout=30000)
    no_sideways_scroll(page, "28-fixed")
    subprocess.run(["sudo", "docker", "rm", "-f", "fleet-broken"], check=True)
    page.get_by_role("link", name="Command center").click()
    page.get_by_role("link", name="Command line", exact=True).click()
    page.get_by_role("button", name="ss -tulpn").click()
    expect(page.locator(".console article").first).to_contain_text("LISTEN", timeout=30000)
    no_sideways_scroll(page, "29-commands")
    page.get_by_role("link", name="Servers", exact=True).click()
    page.locator(".host").click()


def discovery(page):
    """The app from before is known, stopped and started again: a change, a check that starts by itself, and the review."""
    page.get_by_role("link", name="Command center").click()
    page.get_by_role("link", name="Discovery", exact=True).click()
    panel = page.get_by_label("Infrastructure discovery")
    panel.get_by_role("button", name="Scan now").click()
    expect(panel.get_by_role("button", name="Scan now")).to_be_enabled(timeout=60000)
    subprocess.run(["sudo", "docker", "run", "-d", "--name", "fleet-found", "-p", "8098:80", "nginx:alpine"], check=True)
    panel.get_by_role("button", name="Scan now").click()
    expect(panel.get_by_role("button", name="Scan now")).to_be_enabled(timeout=60000)
    panel.get_by_role("link", name="to review").click()
    expect(page.locator(".list li", has_text="fleet-found")).to_contain_text("New", timeout=30000)
    no_sideways_scroll(page, "18-changes")
    page.get_by_role("link", name="Integrations").click()
    app = page.locator(".containers > li", has_text="fleet-found")
    expect(app.locator(".state")).to_have_text("Answers", timeout=100000)  # a round is a minute
    no_sideways_scroll(page, "19-integrations")
    page.get_by_role("link", name="Inventory").click()
    expect(page.locator(".list li", has_text="fleet-test-app").first).to_be_visible(timeout=30000)
    page.get_by_role("link", name="Changes").click()
    page.get_by_role("button", name="Mark all as reviewed").click()
    expect(page.get_by_text("Nothing to review.")).to_be_visible(timeout=30000)
    subprocess.run(["sudo", "docker", "rm", "-f", "fleet-found"], check=True)
    page.get_by_role("link", name="Servers", exact=True).click()
    page.locator(".host").click()


def lose_and_find_again(page):
    """The SSH server is gone for a while. Fleet notices, and comes back alone."""
    def sudo(*command):
        subprocess.run(["sudo", *command], check=False)
    before = len(problems)
    sudo("systemctl", "stop", "ssh.socket", "ssh.service")
    sudo("pkill", "-KILL", "-u", "patfixit-fleet")
    page.get_by_role("link", name="Servers", exact=True).click()
    expect(page.locator(".host .state")).to_have_text("Offline", timeout=90000)
    page.get_by_role("link", name="Command center").click()
    expect(page.locator(".notice.warn")).to_contain_text("doesn't answer")
    page.get_by_role("link", name="Command line", exact=True).click()
    sudo("systemctl", "start", "ssh.service")
    expect(page.get_by_label("Command", exact=True)).to_be_visible(timeout=120000)
    # While SSH is off, "no answer from the server" is the right answer. Nothing else is.
    problems[before:] = [p for p in problems[before:] if "status of 502" not in p]
    page.get_by_role("link", name="Servers", exact=True).click()
    page.locator(".host").click()


def control_this_machine(page):
    """With the real patfixit.sh: install an app, look at it, restart, stop, start and remove it."""
    page.get_by_role("button", name="Install an app").click(timeout=30000)
    page.get_by_label("Search apps").fill("it-tools")
    act(page, "Install it-tools", "Install", seconds=600)
    expect(page.get_by_role("button", name="Update it-tools")).to_be_visible(timeout=30000)
    page.get_by_role("button", name="Logs of patfixit_it-tools").click(timeout=40000)
    expect(page.locator(".logs pre")).to_contain_text("nginx", timeout=20000)
    act(page, "Restart patfixit_it-tools", "Restart")
    act(page, "Stop patfixit_it-tools", "Stop")
    expect(page.get_by_role("button", name="Start patfixit_it-tools", exact=True)).to_be_visible(timeout=40000)
    act(page, "Start patfixit_it-tools", "Start")
    act(page, "Run a check-up", "Run a check-up", seconds=180)
    no_sideways_scroll(page, "14-control")
    command_center(page)
    act(page, "Remove it-tools", "Remove", seconds=120)
    expect(page.get_by_role("button", name="Update it-tools")).to_have_count(0, timeout=30000)
    assert page.get_by_role("button", name="Stop patfixit-fleet-app-1").count() == 0, "Fleet offers to stop itself"
    page.get_by_role("link", name="Activity").click()
    expect(page.get_by_text("Install: it-tools")).to_be_visible()
    no_sideways_scroll(page, "15-activity")
    page.get_by_role("link", name="Overview").click()
    page.get_by_role("link", name="Run a check-up").click()
    expect(page.get_by_label("Run a check-up")).to_be_checked()
    page.get_by_role("button", name="Run on 1 server").click()
    expect(page.locator(".state")).to_have_text("Done", timeout=180000)
    no_sideways_scroll(page, "16-command-center")
    page.get_by_role("link", name="Servers", exact=True).click()
    page.locator(".host").click()


def ssh_button(page):
    """The page behind the address isn't opened here."""
    page.get_by_role("button", name="SSH", exact=True).click()
    box = page.get_by_label("SSH to")
    expect(box.get_by_role("link", name="Open Termix")).to_have_attribute("href", "https://termix.example:8443")
    box.get_by_label("Your user on this server").fill("anna")
    expect(box.locator("pre")).to_contain_text("anna@")
    no_sideways_scroll(page, "21-ssh")
    page.get_by_role("button", name="SSH", exact=True).click()


def answer_if_asked(page):
    """'Is it you?' comes when the last code is older than 5 minutes. A code works once, so there is a second try."""
    question = page.get_by_role("dialog").filter(has=page.get_by_role("heading", name="Is it you?"))
    for later in (0, 30):
        page.wait_for_timeout(1500)
        if question.count():
            question.get_by_label("New code from your authenticator app").fill(
                pyotp.TOTP(secrets["boss"]).at(time.time() + later))
            question.get_by_role("button", name="Confirm").click()


def customers(page):
    """The server gets a customer, and anna sees only that one."""
    page.get_by_role("link", name="Servers", exact=True).click()
    page.locator(".host").first.click()
    page.get_by_label("Customer").fill("Acme")
    page.get_by_role("button", name="Save", exact=True).click()
    answer_if_asked(page)
    expect(page.get_by_text("Saved.", exact=True)).to_be_visible()
    page.get_by_role("link", name="Users").click()
    expect(page.get_by_text("1 server", exact=True)).to_be_visible()
    page.locator(".sees summary").click()
    page.get_by_label("All servers and devices, also new ones").click()
    answer_if_asked(page)
    expect(page.locator(".sees summary")).to_have_text("Sees: nothing yet")
    page.get_by_label("Acme", exact=True).click()
    answer_if_asked(page)
    expect(page.locator(".sees summary")).to_have_text("Sees: Acme")
    no_sideways_scroll(page, "22-customers")


def connect_this_machine(desk, phone):
    desk.get_by_role("link", name="Settings").click()  # early, while the login's one-time code still counts
    desk.get_by_label("Address of Termix").fill("https://termix.example:8443")
    desk.get_by_role("button", name="Save", exact=True).click()
    expect(desk.get_by_text("Saved.", exact=True)).to_be_visible()
    desk.get_by_role("link", name="Servers", exact=True).click()
    desk.get_by_role("link", name="Add server").click()
    expect(desk.get_by_label("Look and control")).to_be_checked()
    desk.get_by_label("Windows").check()
    desk.get_by_role("button", name="Make a join code").click()
    expect(desk.locator(".steps pre")).to_contain_text("join.ps1")
    desk.get_by_role("button", name="Cancel this code").click()
    desk.get_by_label("Linux").check()
    desk.get_by_role("button", name="Make a join code").click()
    command, code = desk.locator(".steps pre").inner_text(), desk.locator(".bigcode").inner_text()
    no_sideways_scroll(desk, "10-add-server")
    shell = pexpect.spawn("bash", ["-c", f"cd /tmp && {command}"], encoding="utf-8", timeout=60)
    shell.expect("Join code from Fleet")
    shell.sendline(code)
    shell.expect("Now approve")
    shell.expect(r"SSH fingerprint: (\S+)")
    printed = shell.match.group(1)
    shell.expect(pexpect.EOF)
    shell.close()
    assert shell.exitstatus == 0, shell.before
    expect(desk.locator(".waiting .code")).to_have_text(printed, timeout=15000)
    desk.get_by_role("button", name="Approve").click()
    card = desk.locator(".host")
    expect(card).to_be_visible(timeout=15000)
    expect(card.locator(".bar", has_text="CPU")).to_contain_text("%", timeout=40000)
    card.click()
    expect(desk.get_by_role("heading", name="Containers")).to_be_visible()
    expect(desk.get_by_text("Not checked yet")).to_have_count(0, timeout=60000)
    if "--docker" in sys.argv:
        expect(desk.locator(".containers strong", has_text="patfixit-fleet-app-1")).to_be_visible(timeout=60000)
    no_sideways_scroll(desk, "11-server")
    ssh_button(desk)
    if "--docker" in sys.argv:
        control_this_machine(desk)
    if "--docker" in sys.argv:
        several_apps(desk)
        details_and_fix(desk)
        discovery(desk)
    lose_and_find_again(desk)
    desk.get_by_role("link", name="Overview").click()
    expect(desk.get_by_text("1 of 1")).to_be_visible(timeout=15000)
    no_sideways_scroll(desk, "12-overview-live")
    phone.get_by_role("link", name="Overview").click()
    phone.locator(".host").click()
    expect(phone.get_by_role("heading", name="Containers")).to_be_visible()
    assert phone.get_by_role("button", name="Remove from Fleet").count() == 0
    no_sideways_scroll(phone, "13-phone-server")
    customers(desk)


with sync_playwright() as p:
    browser = p.chromium.launch(channel="chrome")
    desk = browser.new_context(ignore_https_errors=True, viewport={"width": 1280, "height": 800}).new_page()
    phone = browser.new_context(ignore_https_errors=True, viewport={"width": 390, "height": 844}, is_mobile=True,
                                has_touch=True).new_page()
    watch(desk), watch(phone)

    desk.goto(url)
    expect(desk.get_by_role("heading", name="Set up Fleet")).to_be_visible()
    no_sideways_scroll(desk, "1-setup")
    desk.get_by_label("Setup code").fill(setup_code)
    desk.get_by_label("User name").fill("boss")
    desk.get_by_label("Password", exact=False).first.fill(PASSWORD)
    desk.get_by_label("Password again").fill("something else entirely")
    desk.get_by_role("button", name="Create admin").click()
    expect(desk.get_by_role("alert")).to_contain_text("different")
    desk.get_by_label("Password again").fill(PASSWORD)
    desk.get_by_role("button", name="Create admin").click()
    expect(desk.get_by_role("heading", name="Log in")).to_be_visible()
    password_login(desk, "boss", "not the password")
    expect(desk.get_by_role("alert")).to_contain_text("Wrong user name or password")
    password_login(desk, "boss")
    expect(desk.locator("img.qr")).to_be_visible()
    no_sideways_scroll(desk, "2-authenticator")
    secrets["boss"], codes = enroll(desk)
    expect(desk.get_by_role("button", name="Open Fleet")).to_be_disabled()
    desk.get_by_label("I saved these codes").check()
    desk.get_by_role("button", name="Open Fleet").click()
    expect(desk.get_by_role("heading", name="Overview")).to_be_visible()
    expect(desk.get_by_role("heading", name="No servers yet")).to_be_visible()

    phone.goto(url)
    no_sideways_scroll(phone, "3-phone-login")
    phone.get_by_role("button", name="Request an account").click()
    phone.get_by_label("User name").fill("anna")
    phone.get_by_label("Password", exact=False).first.fill(PASSWORD)
    phone.get_by_label("Password again").fill(PASSWORD)
    phone.get_by_role("button", name="Send request").click()
    expect(phone.get_by_role("heading", name="Request sent")).to_be_visible()
    phone.get_by_role("button", name="Back to login").click()
    password_login(phone, "anna")
    expect(phone.get_by_role("alert")).to_contain_text("approve")

    desk.reload()
    expect(desk.get_by_text("1 account is waiting")).to_be_visible()
    no_sideways_scroll(desk, "4-overview")
    desk.get_by_role("link", name="Review").click()
    desk.get_by_label("Role for anna").select_option("operator")
    no_sideways_scroll(desk, "5-users")
    desk.get_by_role("button", name="Approve").click()
    expect(desk.get_by_label("Role of anna")).to_have_value("operator")

    password_login(phone, "anna")
    expect(phone.locator("img.qr")).to_be_visible()
    no_sideways_scroll(phone, "6-phone-authenticator")
    enroll(phone)
    phone.get_by_label("I saved these codes").check()
    phone.get_by_role("button", name="Open Fleet").click()
    expect(phone.get_by_role("heading", name="Overview")).to_be_visible()
    assert phone.get_by_role("link", name="Users").count() == 0
    no_sideways_scroll(phone, "7-phone-overview")
    phone.get_by_role("link", name="Settings").click()
    expect(phone.get_by_text("This device")).to_be_visible()
    phone.get_by_label("Light colors").check()
    no_sideways_scroll(phone, "8-phone-account-light")

    if "--join" in sys.argv:
        connect_this_machine(desk, phone)

    desk.get_by_role("link", name="Audit log").click()
    expect(desk.get_by_text("Account changed").first).to_be_visible()
    no_sideways_scroll(desk, "9-audit")
    desk.get_by_role("link", name="Users").click()
    desk.get_by_role("button", name="Switch off").click()
    if "--docker" in sys.argv:
        code_is_old()
        desk.get_by_role("button", name="Really switch off").click()
        question = desk.get_by_role("dialog")
        expect(question.get_by_role("heading", name="Is it you?")).to_be_visible()
        no_sideways_scroll(desk, "20-new-code")
        question.get_by_role("button", name="Cancel").click()
        expect(desk.get_by_role("alert")).to_contain_text("Nothing was changed")
        expect(desk.get_by_text("Switched off", exact=True)).to_have_count(0)
        desk.get_by_role("button", name="Switch off").click()
    desk.get_by_role("button", name="Really switch off").click()
    if "--docker" in sys.argv:
        time.sleep(31 - time.time() % 30)  # a code works only once, and the one of now may be used already
        question.get_by_label("New code from your authenticator app").fill(pyotp.TOTP(secrets["boss"]).now())
        question.get_by_role("button", name="Confirm").click()
    expect(desk.get_by_text("Switched off", exact=True)).to_be_visible()
    phone.reload()
    expect(phone.get_by_role("heading", name="Log in")).to_be_visible()

    desk.get_by_role("button", name="Log out").click()
    password_login(desk, "boss")
    desk.get_by_role("button", name="I don't have my phone").click()
    desk.get_by_label("Recovery code").fill(codes[0])
    desk.get_by_role("button", name="Log in").click()
    expect(desk.get_by_role("heading", name="Users")).to_be_visible()  # back on the page from before
    browser.close()

assert not problems, problems
print("Browser test passed")
