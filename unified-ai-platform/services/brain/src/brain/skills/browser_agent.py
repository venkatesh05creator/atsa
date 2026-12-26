"""Safe DOM-based Browser Agent using Playwright (Edge/Chrome channel, no blind pixels)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .dispatcher import is_safe_http_url


@dataclass(frozen=True)
class DomItem:
    item_id: int
    tag: str
    role: str
    label: str
    selector: str


def is_playwright_available() -> bool:
    try:
        import playwright  # noqa: F401

        return True
    except ImportError:
        return False


def format_dom_items(items: list[DomItem]) -> str:
    if not items:
        return ""
    return "\n".join(f'[{it.item_id}] <{it.tag}> "{it.label}"' for it in items)


class PlaywrightDomAgent:
    """Controls a dedicated browser window via Playwright DOM inspection.

    Blocks unsafe URL schemes and never reads password input values (SEC_008).
    """

    def __init__(self, *, headless: bool = False, channel: str = "msedge") -> None:
        self._headless = headless
        self._channel = channel
        self._pw: Any = None
        self._browser: Any = None
        self._page: Any = None

    def ensure_started(self) -> None:
        if self._page is not None:
            return
        from playwright.sync_api import sync_playwright  # type: ignore[import-not-found]

        self._pw = sync_playwright().start()
        try:
            self._browser = self._pw.chromium.launch(headless=self._headless, channel=self._channel)
        except Exception:  # noqa: BLE001
            self._browser = self._pw.chromium.launch(headless=self._headless)
        self._page = self._browser.new_page()

    def navigate(self, url: str) -> str:
        if not is_safe_http_url(url):
            raise ValueError(f"Blocked unsafe URL scheme: {url}")
        self.ensure_started()
        self._page.goto(url, wait_until="domcontentloaded", timeout=15000)
        return str(self._page.url)

    def extract_dom_items(self, *, max_items: int = 50) -> list[DomItem]:
        self.ensure_started()
        js = """
        (limit) => {
          const out = [];
          const els = document.querySelectorAll('a, button, input, textarea, [role="button"], [role="link"]');
          for (const el of els) {
            if (out.length >= limit) break;
            if (el.type === 'password') continue;
            const rect = el.getBoundingClientRect();
            if (rect.width === 0 || rect.height === 0) continue;
            const label = (
              el.getAttribute('aria-label') ||
              el.getAttribute('placeholder') ||
              el.innerText ||
              el.getAttribute('title') ||
              ''
            ).trim().slice(0, 60);
            if (!label) continue;
            const tag = el.tagName.toLowerCase();
            let selector = tag;
            if (el.getAttribute('aria-label')) {
              selector = `${tag}[aria-label="${el.getAttribute('aria-label').replace(/"/g, '\\"')}"]`;
            } else if (el.getAttribute('placeholder')) {
              selector = `${tag}[placeholder="${el.getAttribute('placeholder').replace(/"/g, '\\"')}"]`;
            } else if (el.id) {
              selector = `#${CSS.escape(el.id)}`;
            }
            out.push({ tag, role: el.getAttribute('role') || tag, label, selector });
          }
          return out;
        }
        """
        raw = self._page.evaluate(js, max_items)
        return [
            DomItem(
                item_id=i + 1,
                tag=str(r["tag"]),
                role=str(r["role"]),
                label=str(r["label"]),
                selector=str(r["selector"]),
            )
            for i, r in enumerate(raw)
        ]

    def click_selector(self, selector: str) -> str:
        self.ensure_started()
        before_url = str(self._page.url)
        self._page.locator(selector).first.click(timeout=5000)
        self._page.wait_for_timeout(300)
        after_url = str(self._page.url)
        return f"Clicked '{selector}' (url_changed={before_url != after_url})"

    def type_selector(self, selector: str, text: str, *, submit: bool = False) -> str:
        self.ensure_started()
        loc = self._page.locator(selector).first
        loc.click(timeout=5000)
        loc.fill(text, timeout=5000)
        if submit:
            loc.press("Enter")
        return f"Typed into '{selector}' (submit={submit})"

    def close(self) -> None:
        try:
            if self._browser is not None:
                self._browser.close()
        finally:
            if self._pw is not None:
                self._pw.stop()
            self._page = None
            self._browser = None
            self._pw = None
