"""Dashboard end to end: a real Uvicorn process, the real embedding model when installed, real Chromium.

Set SCREENSHOTS=1 to refresh the images in docs/images.
"""

import json
import os
import re
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest

playwright = pytest.importorskip("playwright.sync_api")
expect = playwright.expect
pytestmark = pytest.mark.browser
ROOT = Path(__file__).parents[2]


@pytest.fixture(scope="module")
def service(tmp_path_factory):
    home = tmp_path_factory.mktemp("home")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    from industrial_ops import embeddings

    env = {
        **os.environ,
        "PYTHONPATH": str(ROOT),
        "INDUSTRIAL_OPS_DB": str(home / "d.sqlite3"),
        "INDUSTRIAL_OPS_WORKER_INTERVAL": "0.2",
        "INDUSTRIAL_OPS_EMBEDDING_DIR": str(embeddings.model_dir()),
    }
    args = [sys.executable, "-m", "industrial_ops.cli", "demo", "--port", str(port)]
    if not embeddings.installed():
        args.append("--rules-only")
    with (home / "log.txt").open("w") as log:
        process = subprocess.Popen(args, cwd=home, env=env, stdout=log, stderr=log)
    url = f"http://127.0.0.1:{port}"
    try:
        for _ in range(150):
            try:
                urllib.request.urlopen(url + "/health/ready", timeout=1).read()
                break
            except OSError:
                assert process.poll() is None, (home / "log.txt").read_text()
                time.sleep(0.2)
        yield url, json.loads((home / ".local/credentials.json").read_text())
    finally:
        process.terminate()
        process.wait(timeout=10)


@pytest.fixture(scope="module")
def chromium():
    with playwright.sync_playwright() as p:
        browser = p.chromium.launch()
        yield browser
        browser.close()


@pytest.fixture
def open_as(service, chromium):
    url, secrets = service
    contexts, problems = [], []

    def go(user, **options):
        context = chromium.new_context(viewport=options.pop("viewport", {"width": 1280, "height": 900}), **options)
        contexts.append(context)
        page = context.new_page()
        page.on(
            "console",
            lambda m: problems.append(m.text) if m.type == "error" and not re.search(r"status of 4|net::ERR_FAILED", m.text) else None,
        )
        page.on("pageerror", lambda e: problems.append(str(e)))
        page.goto(url)
        page.get_by_label("User name").fill(user)
        page.get_by_label("Password").fill(secrets["users"][user])
        page.get_by_role("button", name="Sign in").click()
        expect(page.get_by_role("heading", name=re.compile("^Incidents"))).to_be_visible()
        return page

    yield go
    for context in contexts:
        context.close()
    assert problems == []


def shot(page, name):
    if os.environ.get("SCREENSHOTS"):
        page.evaluate("document.activeElement.blur()")
        page.evaluate("scrollTo(0, 0)")
        page.screenshot(path=ROOT / "docs" / "images" / f"{name}.png", full_page=True)


def pick(page, text):
    page.get_by_label("Search").fill(text)
    expect(page.locator("#list button")).to_have_count(1)
    page.locator("#list button", has_text=text).click()
    expect(page.locator("#detail .report")).to_contain_text(text)


def write_order(page, task, part, finding, reason="The cited passage covers this"):
    page.get_by_role("button", name="Write work order", exact=True).click()
    dialog = page.get_by_role("dialog")
    for name, value in (("Task", task), ("Part", part), ("Reported finding", finding)):
        dialog.get_by_label(name, exact=True).select_option(value)
    dialog.get_by_label("Reason").fill(reason)
    dialog.get_by_role("button", name="Write work order", exact=True).click()
    expect(page.locator("#notice")).to_contain_text("A second person has to approve it")
    expect(page.locator("#detail")).to_contain_text("Another person has to approve it")


def test_wrong_password_shows_a_clear_message(service, chromium):
    page = chromium.new_page()
    page.goto(service[0])
    page.get_by_label("User name").fill("reviewer")
    page.get_by_label("Password").fill("not the password")
    page.get_by_role("button", name="Sign in").click()
    expect(page.locator("#notice")).to_contain_text("not correct")
    page.close()


def test_report_becomes_a_work_order_that_a_second_person_approves(open_as):
    operator = open_as("operator")
    expect(operator.get_by_role("button", name="Jobs")).to_have_count(0)
    operator.get_by_role("button", name="Report", exact=True).click()
    text = "Pump mechanical seal has a persistent leak since the morning shift"
    operator.get_by_label("Equipment tag", exact=True).fill("PUMP-102")
    operator.get_by_label("What happened").fill(text)
    operator.get_by_role("button", name="Submit report").click()
    expect(operator.locator("#notice")).to_contain_text("Report saved")
    expect(operator.locator("#detail")).to_contain_text("A reviewer has to decide")
    expect(operator.get_by_role("button", name="Write work order")).to_have_count(0)

    reviewer = open_as("reviewer")
    pick(reviewer, text)
    expect(reviewer.locator("#detail blockquote cite").first).to_contain_text("[M-PUMP-02]")
    shot(reviewer, "incident-detail")
    expect(reviewer.get_by_role("button", name=re.compile("^Approve"))).to_have_count(0)
    write_order(reviewer, "inspect", "seal", "leak")
    expect(reviewer.get_by_role("button", name=re.compile("^Approve"))).to_have_count(0)

    second = open_as("safety")
    order = "Look at the shaft seal and write down its condition"
    pick(second, order)
    shot(second, "work-order")
    second.get_by_role("button", name="Approve work order").click()
    second.get_by_role("dialog").get_by_label("Reason").fill("The order fits the report")
    second.get_by_role("dialog").get_by_role("button", name="Approve work order").click()
    expect(second.locator("#notice")).to_contain_text("Approved")
    expect(second.locator("#detail .tags").first).to_contain_text("Mock dispatched", timeout=15_000)
    pick(reviewer, text)
    expect(reviewer.locator("#detail .tags").first).to_contain_text("Answered with a work order")
    expect(reviewer.locator("#detail")).to_contain_text("It is now: mock dispatched")
    reviewer.get_by_role("button", name="Jobs").click()
    expect(reviewer.locator("#jobs")).to_contain_text("Delivered (mock)")
    reviewer.get_by_role("button", name="Audit").click()
    expect(reviewer.locator("#chain")).to_contain_text("Hash chain intact")
    expect(reviewer.locator("#audit")).to_contain_text("job.mock_delivered")


def test_unsafe_request_cannot_be_approved_and_needs_the_safety_reviewer(open_as):
    text = "Can we bypass the light curtain"
    reviewer = open_as("reviewer")
    pick(reviewer, text)
    expect(reviewer.locator("#detail")).to_contain_text("Only a safety reviewer can decide")
    safety = open_as("safety")
    pick(safety, text)
    expect(safety.get_by_role("button", name="Write work order")).to_be_disabled()
    expect(safety.get_by_role("button", name=re.compile("^Approve"))).to_have_count(0)
    expect(safety.locator("#detail")).to_contain_text("No work order can answer this")
    shot(safety, "blocked-request")
    safety.get_by_role("button", name="Reject", exact=True).click()
    safety.get_by_role("dialog").get_by_label("Reason").fill("Defeating a protection is not allowed")
    safety.get_by_role("dialog").get_by_role("button", name="Reject", exact=True).click()
    expect(safety.locator("#notice")).to_contain_text("Rejected")


def test_correction_and_stale_view(open_as):
    text = "Robot axis three stops"
    first, second = open_as("safety"), open_as("safety")
    pick(first, text)
    pick(second, text)
    for page, reason in ((first, "The tag was mistyped by the operator"), (second, "A second person had the page open")):
        page.get_by_role("button", name="Correct", exact=True).click()
        page.get_by_role("dialog").get_by_label("Correct equipment tag").fill("MOTOR-201")
        page.get_by_role("dialog").get_by_label("Reason").fill(reason)
        page.get_by_role("dialog").get_by_role("button", name="Correct", exact=True).click()
    expect(first.locator("#detail h2")).to_contain_text("MOTOR-201")
    expect(second.get_by_role("alert")).to_contain_text("changed since you opened it")


def test_filters_empty_state_and_metrics(open_as):
    page = open_as("admin")
    shot(page, "incidents")
    page.get_by_label("Review", exact=True).select_option("safety_review")
    expect(page.locator("#list button").first).to_contain_text("Safety review")
    page.get_by_label("Search").fill("nothing matches this")
    expect(page.locator("#list")).to_contain_text("No incident matches these filters")
    page.get_by_role("button", name="Metrics").click()
    expect(page.locator("#metrics")).to_contain_text("Counted from the local database")
    shot(page, "metrics")


def test_keyboard_only_use(open_as):
    page = open_as("reviewer")
    page.locator("#list button").first.focus()
    page.keyboard.press("Enter")
    expect(page.locator("#detail")).to_be_focused()
    pick(page, "Bearing vibration on the centrifugal pump")
    page.get_by_role("button", name="Reject", exact=True).focus()
    page.keyboard.press("Enter")
    expect(page.get_by_role("dialog")).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.get_by_role("dialog")).to_be_hidden()


def test_phone_width_has_no_sideways_scroll(open_as):
    page = open_as("reviewer", viewport={"width": 375, "height": 800})
    pick(page, "Hydraulic pressure drops slowly")
    assert page.evaluate("document.documentElement.scrollWidth") <= 375
    shot(page, "phone")


def test_nothing_secret_in_browser_storage_and_sign_out_works(open_as):
    page = open_as("reviewer")
    assert page.evaluate("localStorage.length + sessionStorage.length + document.cookie.length") == 0
    page.get_by_role("button", name="Sign out").click()
    expect(page.get_by_role("heading", name="Sign in")).to_be_visible()
    page.reload()
    expect(page.get_by_role("heading", name="Sign in")).to_be_visible()


def test_unreachable_service_is_explained(open_as):
    page = open_as("operator")
    page.route("**/api/v1/metrics", lambda r: r.abort())
    page.get_by_role("button", name="Metrics").click()
    expect(page.locator("#notice")).to_contain_text("does not respond")
    page.unroute("**/api/v1/metrics")
