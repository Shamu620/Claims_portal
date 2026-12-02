"""Key user journeys (Playwright). See conftest.py for how to run."""
import re

from conftest import check_a11y, login
from playwright.sync_api import expect


def test_login_filter_open_edit_export(signed_in):
    page = signed_in
    csp_errors = []
    page.on("console", lambda m: csp_errors.append(m.text) if "Content Security Policy" in m.text else None)
    page.goto("/Home/claims/motor/")
    expect(page.locator("#claims-table tbody tr[data-id]").first).to_be_visible()
    check_a11y(page)

    # Filter: the URL updates and only the table is swapped
    page.select_option("#f-sub", "Pending with client")
    expect(page).to_have_url(re.compile(r"sub_status=Pending\+with\+client"))
    expect(page.locator(".chip").first).to_contain_text("Sub-status")

    # Open a claim in the drawer, edit, save with Ctrl+S
    page.locator("#claims-table tbody tr[data-id]").first.click()
    expect(page.locator("#drawer")).to_be_visible()
    page.click("[data-edit-claim]")
    page.fill("#f-notes", "Updated by the end-to-end test")
    expect(page.locator("#save-label")).to_have_text("Save 1 change")
    page.keyboard.press("Control+s")
    expect(page.locator(".toast-success").first).to_contain_text("saved")
    page.click("#drawer >> text=History")
    expect(page.locator(".timeline")).to_contain_text("Notes")
    page.keyboard.press("Escape")

    # Export what I see
    with page.expect_download() as download:
        page.click("[data-export]")
    assert download.value.suggested_filename.endswith(".xlsx")
    assert not csp_errors, csp_errors


def test_no_full_reload_on_navigation(signed_in):
    page = signed_in
    page.goto("/Home/")
    page.evaluate("window.__marker = 1")
    page.click(".sidebar >> text=Motor")
    expect(page).to_have_url(re.compile("/Home/claims/motor/"))
    assert page.evaluate("window.__marker") == 1  # same document: only <main> was swapped


def test_forgot_password_page(page):
    page.goto("/recover-password/")
    expect(page.locator("input[type=email]").first).to_be_visible()
    check_a11y(page)


def test_first_login_must_change_password(page):
    login(page, "e2e-first")
    expect(page).to_have_url(re.compile("first-time-password-change"))
    check_a11y(page)


def test_user_management_page_loads(signed_in):
    page = signed_in
    page.goto("/user-management/")
    expect(page.locator("h1").first).to_be_visible()
    check_a11y(page)


def test_reports_and_dashboard(signed_in):
    page = signed_in
    for url in ("/Home/", "/Home/reports/underwriters/", "/Home/reports/trends/"):
        page.goto(url)
        expect(page.locator("h1").first).to_be_visible()
        check_a11y(page)
