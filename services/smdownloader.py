"""/dl engine: SMDownloader's public browser downloader (no account, no stored session).

The site has no JSON API: it resolves a public post in a browser and then offers the
finished file as a normal browser download. We therefore use a throw-away Chromium
context for each request and save the download it produces. Nothing is stored between
requests (no cookies, no session id, no storage state).
"""
from __future__ import annotations

import asyncio
import os
from pathlib import Path

SITE = "https://www.smdownloader.com/"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
DOWNLOAD_BUTTON = re.compile(r"^Download (?:Video|Audio|Track|Image|GIF|Cover|File|Files|ZIP)", re.I)


class SMDError(Exception):
    pass


def enabled() -> bool:
    return os.getenv("SMDOWNLOADER_ENABLED", "1").strip() != "0"


def _kind(path: str) -> str:
    return "photo" if Path(path).suffix.lower() in (".jpg", ".jpeg", ".png", ".webp", ".gif") else "video"


def _size(path: str) -> int:
    try:
        return os.path.getsize(path)
    except OSError:
        return 0


async def _wait_for_result(page, timeout: float) -> None:
    """Wait until the extractor leaves its progress screen and shows a save action."""
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        body = (await page.locator("body").inner_text()).lower()
        if any(x in body for x in ("download video", "download audio", "download track", "download image",
                                   "download gif", "download file", "download zip", "download cover")):
            return
        if any(x in body for x in ("couldn't", "failed", "not supported", "private", "login", "no media",
                                   "link expired", "removed")):
            raise SMDError("the post could not be resolved")
        await page.wait_for_timeout(750)
    raise SMDError("timed out while resolving the post")


async def _consent(page) -> None:
    """The first save can ask the visitor to confirm they may download the content."""
    box = page.locator('input[type="checkbox"]')
    if await box.count():
        try:
            if not await box.first.is_checked():
                await box.first.check()
        except Exception:  # noqa: BLE001
            pass
    for name in ("Continue", "Confirm", "Agree", "I agree"):
        btn = page.get_by_role("button", name=name, exact=False)
        if await btn.count():
            try:
                await btn.first.click()
                await page.wait_for_timeout(300)
                return
            except Exception:  # noqa: BLE001
                pass


def _links_in_dom() -> str:
    # JS expression: every likely media URL in the result, not only <a href>.
    return r"""
    () => {
      const out = [];
      const add = (v) => { if (typeof v === 'string' && /^https?:\/\//i.test(v) && /\.(mp4|m4v|mov|webm|mkv|mp3|m4a|aac|wav|jpg|jpeg|png|webp|gif)(\?|$)/i.test(v)) out.push(v); };
      for (const el of document.querySelectorAll('a[href],video[src],audio[src],source[src],img[src]')) {
        add(el.getAttribute('href')); add(el.getAttribute('src'));
      }
      for (const el of document.querySelectorAll('*')) {
        for (const a of el.attributes || []) {
          if (/^(data-|href$|src$)/i.test(a.name)) add(a.value);
        }
      }
      return out;
    }
    """


async def _collect_links(page) -> list[str]:
    try:
        found = await page.evaluate(_links_in_dom())
    except Exception:  # noqa: BLE001
        found = []
    seen, out = set(), []
    for u in found or []:
        if u not in seen:
            seen.add(u)
            out.append(u)
    return out


async def _save_download(download, folder: str, n: int) -> str:
    name = download.suggested_filename or ""
    ext = Path(name).suffix.lower()
    if ext not in (".mp4", ".m4v", ".mov", ".webm", ".mkv", ".mp3", ".m4a", ".aac", ".wav", ".jpg", ".jpeg", ".png", ".webp", ".gif"):
        ext = ".mp4"
    path = os.path.join(folder, f"sm{n}{ext}")
    await download.save_as(path)
    if _size(path) < 1024:
        raise SMDError("the site returned an empty file")
    return path


async def _download_buttons(page, folder: str) -> list[str]:
    """Click the result's Download buttons and capture the browser downloads."""
    out: list[str] = []
    buttons = page.get_by_role("button", name=DOWNLOAD_BUTTON)
    count = min(await buttons.count(), 10)
    for i in range(count):
        btn = buttons.nth(i)
        try:
            if not await btn.is_visible():
                continue
            async with page.expect_download(timeout=15000) as dl:
                await btn.click()
            path = await _save_download(await dl.value, folder, len(out) + 1)
            out.append(path)
        except Exception:  # noqa: BLE001
            continue
    return out


async def fetch(url: str, folder: str, timeout: float = 100.0) -> list[tuple[str, str]]:
    """Resolve one public link through SMDownloader and return (path, kind) pairs."""
    if not enabled():
        raise SMDError("disabled")
    try:
        from playwright.async_api import async_playwright
    except Exception as e:  # noqa: BLE001
        raise SMDError("browser is not installed") from e

    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True, args=["--no-sandbox", "--disable-dev-shm-usage"])
            try:
                ctx = await browser.new_context(user_agent=UA, locale="en-US", viewport={"width": 1280, "height": 900})
                page = await ctx.new_page()
                page.set_default_timeout(30000)
                await page.goto(SITE, wait_until="domcontentloaded", timeout=45000)
                await page.wait_for_timeout(1200)
                inp = page.locator("#extract-url")
                if not await inp.count():
                    raise SMDError("the downloader form was not found")
                await inp.click()
                await page.keyboard.type(url, delay=8)
                await page.get_by_role("button", name="Download", exact=True).click()
                await _wait_for_result(page, timeout)
                await _consent(page)
                got = await _download_buttons(page, folder)
                if not got:
                    # Some results expose direct CDN links instead of a browser download.
                    for i, link in enumerate((await _collect_links(page))[:10], 1):
                        ext = Path(link.split("?", 1)[0]).suffix.lower() or ".mp4"
                        path = os.path.join(folder, f"sm{i}{ext}")
                        try:
                            resp = await ctx.request.get(link, headers={"Referer": SITE, "User-Agent": UA}, timeout=60000)
                            if resp.ok:
                                with open(path, "wb") as f:
                                    f.write(await resp.body())
                                if _size(path) > 1024:
                                    got.append(path)
                        except Exception:  # noqa: BLE001
                            continue
                if not got:
                    raise SMDError("no downloadable file was returned")
                return [(p, _kind(p)) for p in got]
            finally:
                await browser.close()
    except SMDError:
        raise
    except asyncio.TimeoutError as e:
        raise SMDError("timed out") from e
    except Exception as e:  # noqa: BLE001
        raise SMDError(f"{type(e).__name__}: {str(e)[:120]}") from e
