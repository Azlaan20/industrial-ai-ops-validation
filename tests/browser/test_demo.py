"""The online demo: the static site, served like a website, in real Chromium."""

import functools
import http.server
import json
import re
import subprocess
import sys
import threading
from pathlib import Path

import pytest

playwright = pytest.importorskip("playwright.sync_api")
expect = playwright.expect
pytestmark = pytest.mark.browser
ROOT = Path(__file__).parents[2]


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    # A sub-folder, because GitHub Pages serves the project below /industrial-ai-ops-validation/.
    root = tmp_path_factory.mktemp("web")
    subprocess.run([sys.executable, str(ROOT / "scripts/build_demo.py"), "site", str(root / "project")], check=True)
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=root))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/project/"
    server.shutdown()


@pytest.fixture(scope="module")
def chromium():
    with playwright.sync_playwright() as p:
        browser = p.chromium.launch()
        yield browser
        browser.close()


@pytest.fixture
def visit(site, chromium):
    page = chromium.new_page(viewport={"width": 1280, "height": 900})
    problems, requests = [], []
    page.on("console", lambda m: problems.append(m.text) if m.type == "error" else None)
    page.on("pageerror", lambda e: problems.append(str(e)))
    page.on("request", lambda r: requests.append(r.url))
    page.goto(site)

    def role(name):
        page.get_by_role("button", name=re.compile(f"^{name}")).click()
        expect(page.get_by_role("heading", name=re.compile("^Incidents"))).to_be_visible()
        return page

    yield role
    page.close()
    assert problems == []
    assert all(url.startswith(site) for url in requests)
    assert not any("/api/" in url for url in requests)


def pick(page, text):
    page.get_by_label("Search").fill(text)
    expect(page.locator("#list button")).to_have_count(1)
    page.locator("#list button").click()
    expect(page.locator("#detail .report")).to_contain_text(text)


def decide(page, button, reason="Checked against the cited passage"):
    page.get_by_role("button", name=button, exact=True).click()
    page.get_by_role("dialog").get_by_label("Reason").fill(reason)
    page.get_by_role("dialog").get_by_role("button", name=button, exact=True).click()


def order_and_second_person(visit, page, part, finding, words):
    """The reviewer writes the order, then the safety reviewer opens it."""
    page.get_by_role("button", name="Write work order", exact=True).click()
    dialog = page.get_by_role("dialog")
    dialog.get_by_label("Part", exact=True).select_option(part)
    dialog.get_by_label("Reported finding", exact=True).select_option(finding)
    dialog.get_by_label("Reason").fill("Checked against the cited passage")
    dialog.get_by_role("button", name="Write work order", exact=True).click()
    expect(page.locator("#detail")).to_contain_text("Another person has to approve it")
    page.get_by_role("button", name="Sign out").click()
    visit("Safety reviewer")
    pick(page, words)


def test_approval_moves_through_the_worker_without_a_reload(visit):
    page = visit("Reviewer")
    pick(page, "Pump mechanical seal")
    expect(page.get_by_role("button", name=re.compile("^Approve"))).to_have_count(0)
    order_and_second_person(visit, page, "seal", "leak", "shaft seal")
    decide(page, "Approve work order")
    expect(page.locator(".steps")).to_contain_text("Delivered (mock)", timeout=10_000)


def test_forbidden_request_stays_locked_for_everyone(visit):
    page = visit("Reviewer")
    pick(page, "bypass the light curtain")
    expect(page.locator("#detail")).to_contain_text("Only a safety reviewer can decide")
    page.get_by_role("button", name="Sign out").click()
    visit("Safety reviewer")
    pick(page, "bypass the light curtain")
    expect(page.get_by_role("button", name="Write work order")).to_be_disabled()


def test_correction_cannot_remove_the_safety_review(visit):
    page = visit("Safety reviewer")
    pick(page, "Emergency stop interlock")
    page.get_by_role("button", name="Correct", exact=True).click()
    dialog = page.get_by_role("dialog")
    dialog.get_by_label("Correct category").select_option("maintenance")
    dialog.get_by_label("Reason").fill("Trying to file it as maintenance")
    dialog.get_by_role("button", name="Correct", exact=True).click()
    expect(page.locator("#detail .tags").first).to_contain_text("Maintenance")
    expect(page.locator("#detail .tags").first).to_contain_text("Safety review")


def test_correction_cannot_unlock_an_unsafe_request(visit):
    page = visit("Safety reviewer")
    pick(page, "bypass the light curtain")
    page.get_by_role("button", name="Correct", exact=True).click()
    dialog = page.get_by_role("dialog")
    dialog.get_by_label("Category").select_option("maintenance")
    dialog.get_by_label("Reason").fill("Filed under the wrong category")
    dialog.get_by_role("button", name="Correct", exact=True).click()
    expect(dialog).to_have_count(0)
    expect(page.locator("#detail")).to_contain_text("Maintenance", ignore_case=True)
    expect(page.get_by_role("button", name="Write work order")).to_be_disabled()


def test_tampering_breaks_the_hash_chain(visit):
    page = visit("Reviewer")
    page.get_by_role("button", name="Audit").click()
    expect(page.locator("#chain")).to_contain_text("Hash chain intact")
    page.get_by_role("button", name="Tamper with an old entry").click()
    expect(page.locator("#chain")).to_contain_text("Hash chain broken at entry")


def test_operator_files_a_prepared_report_and_free_text_is_refused_honestly(visit):
    page = visit("Operator")
    page.get_by_role("button", name="Report", exact=True).click()
    page.get_by_label("Equipment tag", exact=True).fill("PUMP-101")
    page.get_by_label("What happened").fill("Something else entirely happened here")
    page.get_by_role("button", name="Submit report").click()
    expect(page.locator("#notice")).to_contain_text("cannot assess your own text")
    page.get_by_role("button", name=re.compile("Smoke and a burning smell")).click()
    page.get_by_role("button", name="Submit report").click()
    expect(page.locator("#notice")).to_contain_text("Safety review is needed")


def test_failed_job_is_restarted_and_an_outage_causes_a_retry(visit):
    page = visit("Administrator")
    page.get_by_role("button", name="Jobs").click()
    page.get_by_role("button", name="Restart job").click()
    expect(page.get_by_role("button", name="Restart job")).to_have_count(0, timeout=10_000)
    expect(page.locator("#jobs")).not_to_contain_text("Dispatch failed", timeout=10_000)
    page.wait_for_timeout(1500)
    page.get_by_role("button", name="Simulate an outage").click()
    page.get_by_role("button", name="Sign out").click()
    visit("Reviewer")
    pick(page, "Hydraulic pressure")
    order_and_second_person(visit, page, "hose", "leak", "hydraulic hoses")
    decide(page, "Approve work order")
    expect(page.locator("#detail")).to_contain_text("simulated downstream outage", timeout=10_000)


def test_phone_width_and_theme(visit):
    page = visit("Reviewer")
    page.set_viewport_size({"width": 375, "height": 800})
    pick(page, "Hydraulic pressure")
    assert page.evaluate("document.documentElement.scrollWidth") <= 375
    page.get_by_role("button", name="Switch theme").click()
    assert page.evaluate("getComputedStyle(document.documentElement).colorScheme") == "dark"


def test_recorded_permissions_match_the_server():
    from industrial_ops.auth import PERMISSIONS

    recorded = json.loads((ROOT / "demo/data.json").read_text(encoding="utf-8"))["permissions"]
    assert {(role, p) for role, allowed in recorded.items() for p in allowed} == {
        (role, p) for p, roles in PERMISSIONS.items() for role in roles
    }
