"""페이지 수집기.

- StaticFetcher : httpx로 정적 HTML 수집 (빠름, 미리보기/선택자 추론에 사용)
- BrowserFetcher: Playwright(Chromium)로 동적 렌더링, '더보기' 버튼 클릭·다음 페이지 이동 처리
반환값은 페이지별 HTML 목록이며, 추출은 extractor가 담당한다(관심사 분리).
"""
import asyncio
from collections.abc import Awaitable, Callable
from urllib.parse import parse_qsl, urlencode, urljoin, urlparse, urlunparse

import httpx

from app.config import get_settings
from app.crawler.policy import CrawlPolicyError, check_allowed, check_target, throttle
from app.crawler.spec import CrawlSpec

ProgressCb = Callable[[int, int], Awaitable[None]]


async def fetch_static(url: str) -> str:
    s = get_settings()
    await check_allowed(url)
    await throttle(url)
    async with httpx.AsyncClient(
        timeout=s.crawler_timeout_ms / 1000, follow_redirects=False, headers={"User-Agent": s.crawler_user_agent}
    ) as c:
        # 리다이렉트를 직접 따라가며 매 홉마다 정책 재검사(외부→내부망 리다이렉트로 SSRF 우회 방지)
        for _ in range(5):
            r = await c.get(url)
            if r.is_redirect:
                url = str(r.next_request.url) if r.next_request else urljoin(url, r.headers.get("location", ""))
                await check_allowed(url)
                continue
            r.raise_for_status()
            return r.text
        raise httpx.TooManyRedirects("리다이렉트가 5회를 넘었습니다", request=r.request)


def _with_page(url: str, key: str, page: int) -> str:
    p = urlparse(url)
    q = dict(parse_qsl(p.query))
    q[key] = str(page)
    return urlunparse(p._replace(query=urlencode(q)))


async def crawl_pages(spec: CrawlSpec, on_progress: ProgressCb | None = None) -> list[str]:
    """명세에 따라 HTML 스냅숏 목록을 반환한다.

    more_button 모드는 동일 페이지에 누적 로딩되므로 마지막 스냅숏 하나만 반환한다.
    """
    url = str(spec.url)
    pg = spec.pagination
    max_pages = min(pg.max_pages, get_settings().crawler_max_pages)

    if spec.render == "static":
        if pg.mode == "url_param" and pg.url_param:
            pages = []
            for i in range(1, max_pages + 1):
                pages.append(await fetch_static(_with_page(url, pg.url_param, i)))
                if on_progress:
                    await on_progress(i, max_pages)
            return pages
        html = await fetch_static(url)
        if on_progress:
            await on_progress(1, 1)
        return [html]
    return await _crawl_browser(spec, max_pages, on_progress)


async def _crawl_browser(spec: CrawlSpec, max_pages: int, on_progress: ProgressCb | None) -> list[str]:
    from playwright.async_api import async_playwright  # 지연 import (정적 모드만 쓰는 환경 고려)

    s = get_settings()
    url = str(spec.url)
    pg = spec.pagination
    await check_allowed(url)
    snapshots: list[str] = []
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=spec.headless)
        try:
            ctx = await browser.new_context(user_agent=s.crawler_user_agent, locale="ko-KR")
            async def _guard(route):
                # 브라우저 내 모든 요청(이동·리다이렉트·하위 리소스)에 정책 적용 → 내부망 접근 차단
                try:
                    await check_target(route.request.url)
                except CrawlPolicyError:
                    await route.abort("blockedbyclient")
                    return
                await route.continue_()

            await ctx.route("**/*", _guard)
            page = await ctx.new_page()
            page.set_default_timeout(s.crawler_timeout_ms)
            for i in range(1, max_pages + 1):
                target = _with_page(url, pg.url_param, i) if pg.mode == "url_param" and pg.url_param else None
                if i == 1 or target:
                    await throttle(target or url)
                    await page.goto(target or url, wait_until="domcontentloaded")
                    await page.wait_for_timeout(pg.wait_ms)
                if pg.mode != "more_button":
                    snapshots.append(await page.content())
                if on_progress:
                    await on_progress(i, max_pages)
                if i == max_pages:
                    break
                if pg.mode == "more_button" and pg.more_button_selector:
                    btn = page.locator(pg.more_button_selector).first
                    if await btn.count() == 0 or not await btn.is_visible():
                        break
                    await btn.click()
                    await page.wait_for_timeout(pg.wait_ms)
                elif pg.mode == "next_link" and pg.next_link_selector:
                    nxt = page.locator(pg.next_link_selector).first
                    if await nxt.count() == 0:
                        break
                    await throttle(url)
                    await nxt.click()
                    await page.wait_for_load_state("domcontentloaded")
                    await page.wait_for_timeout(pg.wait_ms)
                elif pg.mode == "none":
                    break
            if pg.mode == "more_button":
                snapshots.append(await page.content())
        finally:
            await browser.close()
    await asyncio.sleep(0)
    return snapshots
