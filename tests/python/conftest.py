import os
import re
from pathlib import Path
from urllib.parse import urlsplit

import allure
import httpx
import pytest

from support import Site

PUBLIC = "automationintesting.online"


def pytest_addoption(parser):
    parser.addoption("--q-only", action="store_true")


def pytest_configure(config):
    profile = os.getenv("TEST_PROFILE", "public-smoke")
    url = os.getenv("BASE_URL") or (
        f"https://{PUBLIC}" if profile.startswith("public-") else ""
    )
    host = urlsplit(url).hostname
    if profile not in {"public-smoke", "public-booking", "isolated-regression"}:
        raise pytest.UsageError(f"Unknown TEST_PROFILE: {profile}")
    if not host or urlsplit(url).scheme not in {"http", "https"}:
        raise pytest.UsageError("Set BASE_URL to an HTTP(S) application origin")
    if profile == "isolated-regression" and host.rstrip(".") == PUBLIC:
        raise pytest.UsageError("Isolated regression requires a separate stand")
    if config.getoption("--q-only") and profile == "public-booking":
        raise pytest.UsageError("--q-only requires a read-only or isolated profile")
    config.rbp = profile, url.rstrip("/")


def pytest_collection_modifyitems(config, items):
    profile, _ = config.rbp
    selected, excluded = [], []
    for item in items:
        case = re.match(r"test_((?:API_[A-Z]+|INT|E2E)_\d+)", item.name)
        if case:
            item.user_properties.append(("case_id", case[1].replace("_", "-")))
        q = bool(item.get_closest_marker("q"))
        enabled = q == config.getoption("--q-only")
        if profile == "public-smoke":
            marker = "public_q" if q else "smoke"
            enabled &= bool(item.get_closest_marker(marker))
        if profile == "public-booking":
            enabled &= bool(item.get_closest_marker("public_write"))
        (selected if enabled else excluded).append(item)
    items[:] = selected
    config.hook.pytest_deselected(items=excluded)


def pytest_runtest_setup(item):
    props = dict(item.user_properties)
    case_id = props.get("case_id")
    if not case_id:
        return
    filename = item.path.parent.name
    allure.dynamic.parent_suite("Python")
    allure.dynamic.suite({"api": "API", "integration": "Integration", "e2e": "E2E"}[filename])
    allure.dynamic.label("caseId", case_id)
    allure.dynamic.tag(item.config.rbp[0])


@pytest.hookimpl(wrapper=True, trylast=True)
def pytest_runtest_makereport(item, call):
    report = yield
    if report.when == "setup":
        case_id = dict(item.user_properties).get("case_id")
        if case_id:
            title = (item.function.__doc__ or "").strip().splitlines()
            description = f" · {title[0]}" if title else ""
            variant = f" [{item.callspec.id}]" if hasattr(item, "callspec") else ""
            allure.dynamic.title(f"{case_id}{description}{variant}")
    if report.failed and report.longrepr:
        original = str(report.longrepr)
        safe = re.sub(r"rbp\.[a-z0-9+]+@example\.test|(?<!\d)(?:07000000000|1234567890)(?!\d)",
                      "[redacted]", original, flags=re.IGNORECASE)
        safe = re.sub(r'(?im)(textbox "(?:Email|Phone|Username|Password)"[^:\n]*:)[^\n]+',
                      r"\1 [redacted]", safe)
        for name in ("ADMIN_USERNAME", "ADMIN_PASSWORD"):
            value = os.getenv(name)
            if value:
                safe = safe.replace(f'fill("{value}")', 'fill("[redacted]")')
        if safe != original:
            report.longrepr = safe
    page = item.funcargs.get("page")
    if report.when == "call" and report.failed and page and not page.is_closed():
        directory = Path(os.getenv("PY_BROWSER_DIR", "artifacts/python-browser"))
        directory.mkdir(parents=True, exist_ok=True)
        name = re.sub(r"[^a-zA-Z0-9_-]", "_", item.name)
        masks = page.locator("input, .detail, .rbc-event, [role=alert]")
        try:
            screenshot = directory / f"{name}.png"
            page.screenshot(path=screenshot, mask=[masks], timeout=3000)
            allure.attach.file(screenshot, name="Masked screenshot", attachment_type=allure.attachment_type.PNG)
        except Exception as error:
            item.user_properties.append(("screenshot", type(error).__name__))
    return report


def pytest_collection_finish(session):
    if session.config.rbp[0] == "public-booking" and len(session.items) != 1:
        raise pytest.UsageError("Select exactly one case with -k E2E_01, INT_02 or INT_05")


@pytest.fixture(scope="session")
def stand(pytestconfig):
    profile, url = pytestconfig.rbp
    paths = ["/", "/admin", "/api/booking/v3/api-docs", "/api/room/v3/api-docs"]
    if profile != "public-smoke":
        paths.extend(["/api/auth/v3/api-docs", "/api/report/v3/api-docs", "/api/message/v3/api-docs"])
    with httpx.Client(base_url=url, timeout=30 if profile == "isolated-regression" else 12) as client:
        for path in paths:
            try:
                response = client.get(path, follow_redirects=True)
            except httpx.RequestError as error:
                pytest.skip(f"BLOCKED stand {url} {path}: {type(error).__name__}")
            expected = "html" if path in paths[:2] else "json"
            if response.status_code != 200 or expected not in response.headers.get("content-type", ""):
                pytest.skip(f"BLOCKED preflight {path}: HTTP {response.status_code}, expected {expected}")
    return profile, url


@pytest.fixture
def site(stand, request):
    with Site(*stand, request.node.user_properties) as current:
        yield current


@pytest.fixture
def browser_context_args(browser_context_args, pytestconfig):
    return dict(browser_context_args, base_url=pytestconfig.rbp[1],
                timezone_id=os.getenv("TEST_TIMEZONE", "UTC"))
