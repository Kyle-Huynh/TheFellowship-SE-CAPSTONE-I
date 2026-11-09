"""Render a page with an installed system browser through Selenium.

Selenium is imported only when a live browser source is used. Fixture runs and
plain HTTP sources therefore keep working without the optional browser package.
"""

from __future__ import annotations

import time
from pathlib import Path


DEFAULT_BROWSER_NAME = "auto"
DEFAULT_BROWSER_WAIT_MS = 3000
SUPPORTED_BROWSERS = ("auto", "chrome", "edge", "firefox")
BROWSER_SETUP_HINT = (
    "install Chrome, Edge, or Firefox and run "
    "'python -m pip install -r requirements.txt' to enable browser-backed sources"
)


class BrowserError(Exception):
    """A system-browser render could not be completed."""


def _selenium_modules():
    """Import Selenium lazily so offline/fixture runs need no browser package."""
    try:
        from selenium import webdriver
        from selenium.webdriver.chrome.options import Options as ChromeOptions
        from selenium.webdriver.edge.options import Options as EdgeOptions
        from selenium.webdriver.firefox.options import Options as FirefoxOptions
    except ImportError as exc:
        raise BrowserError(BROWSER_SETUP_HINT) from exc
    return webdriver, ChromeOptions, EdgeOptions, FirefoxOptions


def _candidate_browsers(name: str, debugger_address: str | None) -> list[str]:
    selected = str(name or DEFAULT_BROWSER_NAME).strip().lower()
    if selected not in SUPPORTED_BROWSERS:
        choices = ", ".join(SUPPORTED_BROWSERS)
        raise BrowserError(f"browser must be one of {choices}; got {name!r}")
    if selected != DEFAULT_BROWSER_NAME:
        return [selected]
    # A debugger address normally belongs to Chromium. Try Edge as well so
    # ``auto`` remains useful on machines where Chrome is not installed.
    if debugger_address:
        return ["chrome", "edge"]
    return ["chrome", "edge", "firefox"]


def _set_page_load_strategy(options) -> None:
    # DOMContentLoaded is enough for the shared post-load wait and avoids
    # hanging on analytics/ad requests that never finish.
    try:
        options.page_load_strategy = "eager"
    except AttributeError:
        options.set_capability("pageLoadStrategy", "eager")


def _build_driver(
    browser: str = DEFAULT_BROWSER_NAME,
    *,
    headless: bool = True,
    user_agent: str | None = None,
    user_data_dir: str | None = None,
    debugger_address: str | None = None,
):
    """Create a Selenium driver for an installed browser.

    ``user_data_dir`` launches an isolated browser profile. ``debugger_address``
    attaches to a browser that the user started with remote debugging enabled;
    Selenium cannot attach to an ordinary already-running browser window.
    """
    if user_data_dir and debugger_address:
        raise BrowserError("browser.userDataDir and browser.debuggerAddress cannot be used together")

    webdriver, chrome_options_type, edge_options_type, firefox_options_type = _selenium_modules()
    errors = []
    for candidate in _candidate_browsers(browser, debugger_address):
        try:
            if candidate == "chrome":
                options = chrome_options_type()
            elif candidate == "edge":
                options = edge_options_type()
            else:
                options = firefox_options_type()
            _set_page_load_strategy(options)

            if headless and not debugger_address:
                options.add_argument("--headless=new" if candidate != "firefox" else "-headless")
            if user_agent:
                if candidate == "firefox":
                    options.set_preference("general.useragent.override", user_agent)
                else:
                    options.add_argument(f"--user-agent={user_agent}")
            if user_data_dir:
                profile = str(Path(user_data_dir).expanduser())
                if candidate == "firefox":
                    options.add_argument("-profile")
                    options.add_argument(profile)
                else:
                    options.add_argument(f"--user-data-dir={profile}")
            if debugger_address:
                if candidate == "firefox":
                    raise BrowserError("browser.debuggerAddress is supported for Chrome or Edge only")
                options.add_experimental_option("debuggerAddress", debugger_address)

            driver_type = getattr(webdriver, candidate.title())
            return driver_type(options=options)
        except BrowserError:
            raise
        except Exception as exc:  # Selenium Manager uses browser-specific exception types.
            errors.append(f"{candidate}: {exc}")

    detail = "; ".join(errors) or "no supported browser was found"
    raise BrowserError(f"could not start a system browser ({detail}); {BROWSER_SETUP_HINT}")


def _wait_for_selector(driver, selector: str, timeout: float) -> None:
    try:
        from selenium.webdriver.common.by import By
        from selenium.webdriver.support.ui import WebDriverWait
    except ImportError as exc:
        raise BrowserError(BROWSER_SETUP_HINT) from exc

    try:
        WebDriverWait(driver, timeout).until(lambda current: current.find_element(By.CSS_SELECTOR, selector))
    except Exception as exc:  # Selenium timeout and invalid selector errors vary by browser.
        raise BrowserError(f"browser did not find selector {selector!r} within {timeout:g}s") from exc


def fetch_rendered_html(
    url: str,
    timeout: float = 60,
    wait_ms: int = DEFAULT_BROWSER_WAIT_MS,
    wait_for: str | None = None,
    user_agent: str | None = None,
    browser: str = DEFAULT_BROWSER_NAME,
    headless: bool = True,
    user_data_dir: str | None = None,
    debugger_address: str | None = None,
) -> str:
    """Open ``url`` in the user's installed browser and return its DOM HTML."""
    driver = _build_driver(
        browser,
        headless=headless,
        user_agent=user_agent,
        user_data_dir=user_data_dir,
        debugger_address=debugger_address,
    )
    try:
        navigation_timeout = max(1.0, float(timeout))
        driver.set_page_load_timeout(navigation_timeout)
        driver.get(url)
        if wait_for:
            _wait_for_selector(driver, wait_for, min(navigation_timeout, 15.0))
        delay = max(0, int(wait_ms))
        if delay:
            time.sleep(delay / 1000)
        html = driver.page_source
        if not isinstance(html, str) or not html.strip():
            raise BrowserError(f"browser returned empty HTML for {url}")
        return html
    except BrowserError:
        raise
    except Exception as exc:  # Keep source failures readable and isolated by the runner.
        raise BrowserError(f"browser fetch failed for {url}: {exc}") from exc
    finally:
        try:
            driver.quit()
        except Exception:
            pass
