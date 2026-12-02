"""The team deployment, end to end: the production build in server mode, with the sign-in proxy's headers.

Playwright stands in for nginx and oauth2-proxy by adding the identity headers the proxy would forward.
"""

import stat
import urllib.error
import urllib.request

import pytest
from playwright.sync_api import Browser, expect
from test_workstation_workflows import select_item

pytestmark = pytest.mark.browser

ALICE = {
    "X-Auth-Request-User": "alice-1234",
    "X-Auth-Request-Email": "alice@example.test",
    "X-Auth-Request-Preferred-Username": "Alice Example",
}


def test_signed_in_user_works_under_the_production_policy(browser: Browser, team_server):
    data = team_server.root / "data"
    assert stat.S_IMODE(data.stat().st_mode) == 0o700

    with pytest.raises(urllib.error.HTTPError) as anonymous:
        urllib.request.urlopen(team_server.url + "/api/project", timeout=5)  # noqa: S310 - owned loopback test server
    assert anonymous.value.code == 401

    context = browser.new_context(extra_http_headers=ALICE)
    # This context is not the fixture's page, so it needs the same allowance for a slow first load.
    context.set_default_timeout(60000)
    page = context.new_page()
    problems: list[str] = []
    page.on(
        "console",
        lambda message: problems.append(message.text) if message.type == "error" else None,
    )
    page.on("pageerror", lambda error: problems.append(str(error)))
    try:
        page.goto(team_server.url)
        expect(page.locator(".ws-user")).to_have_text("Alice Example")

        select_item(page, "Reservoir")
        page.get_by_role("button", name="Edit details").click()
        page.get_by_label("Name", exact=True).fill("Expansion reservoir")
        page.get_by_role("button", name="Save", exact=True).click()
        expect(page.get_by_role("heading", level=1, name="Expansion reservoir")).to_be_visible()

        event = page.request.get(team_server.url + "/api/workspace").json()["events"][-1]
        assert (event["principal"], event["author"]) == ("alice-1234", "Alice Example")
        assert not problems, problems
    finally:
        context.close()
