"""End-to-end tests against a running server.

    E2E_BASE_URL=http://localhost:8000 pytest e2e

The server must use a throw-away database seeded with `manage.py seed_e2e`
(CI does this). Two-factor login stays off (REQUIRE_ADMIN_2FA unset).
"""
import os
from pathlib import Path

import pytest

BASE_URL = os.getenv("E2E_BASE_URL", "http://localhost:8000")
PASSWORD = os.getenv("E2E_PASSWORD", "E2e-Passw0rd!x")
AXE = Path(__file__).resolve().parent.parent / "frontend" / "node_modules" / "axe-core" / "axe.min.js"
AXE_TAGS = ["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]


@pytest.fixture(scope="session")
def browser_context_args(browser_context_args):
    # bypass_csp lets the test inject axe-core; the app itself still runs under its CSP.
    return {**browser_context_args, "base_url": BASE_URL, "bypass_csp": True}


def login(page, username, password=PASSWORD):
    page.goto("/login/")
    page.fill("input[name=user_input]", username)
    page.fill("input[name=password]", password)
    page.click("button[type=submit]")
    page.wait_for_load_state("networkidle")


def check_a11y(page, allow=()):
    """Run axe-core and fail on serious/critical WCAG 2.x A/AA violations."""
    if not AXE.exists():
        pytest.skip("axe-core not installed (cd frontend && npm install)")
    page.evaluate(AXE.read_text(encoding="utf-8"))
    result = page.evaluate("tags => axe.run(document, {runOnly: {type: 'tag', values: tags}})", AXE_TAGS)
    bad = [v for v in result["violations"] if v["impact"] in ("serious", "critical") and v["id"] not in allow]
    assert not bad, "\n".join(f"{v['id']}: {v['help']} ({len(v['nodes'])} nodes)" for v in bad)


@pytest.fixture
def signed_in(page):
    login(page, "e2e-admin")
    return page
