"""
screenshot_pages.py — Full-Page Screenshot Capture for a List of URLs

Takes a comma-separated list of URLs (via --urls or a .txt file) and saves a
full-page JPEG screenshot of each page into a "screenshots" folder.

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
REQUIREMENTS
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Python 3.9+ and Playwright are required.

  1. Create and activate a virtual environment (recommended):

       python3 -m venv .venv
       source .venv/bin/activate          # macOS / Linux
       .venv\\Scripts\\activate             # Windows

  2. Install Playwright:

       pip install playwright

  3. Install the Chromium browser (one-time, ~150 MB):

       playwright install chromium

  4. (macOS only) Fix SSL certificate errors for some HTTPS sites:

       pip install certifi
       export SSL_CERT_FILE=$(python3 -c "import certifi; print(certifi.where())")

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
USAGE
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Pass URLs directly as a comma-separated list:

    python screenshot_pages.py --urls "https://example.com,https://example.com/about"

Or supply a plain-text file with one URL per line:

    python screenshot_pages.py --file urls.txt

Optional flags:

    --output DIR        Folder to save screenshots into (default: screenshots)
    --width  INT        Viewport width in pixels          (default: 1280)
    --height INT        Viewport height in pixels         (default: 800)
    --quality INT       JPEG quality 1-100                (default: 90)
    --wait   INT        Extra milliseconds to wait after page load (default: 1500)
    --no-lazy-scroll    Skip the scroll-to-bottom step that triggers lazy-loaded images

Screenshot filenames are derived from each URL's hostname + path, e.g.:
    example.com_about.jpg

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
EXAMPLES
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
  # Screenshot two pages, save to default ./screenshots folder
  python screenshot_pages.py --urls "https://example.com,https://example.com/contact"

  # Screenshot from a URL list file, custom output folder, higher quality
  python screenshot_pages.py --file my-urls.txt --output exports/shots --quality 95

  # Password-protected staging site
  python screenshot_pages.py --urls "https://staging.example.com" \\
      --basic-auth-user myuser --basic-auth-pass mypass
"""

from __future__ import annotations

import argparse
import asyncio
import re
import sys
from pathlib import Path
from urllib.parse import urlparse


def _url_to_filename(url: str) -> str:
    """Convert a URL to a safe filename (no extension)."""
    parsed = urlparse(url)
    host = parsed.netloc.replace(":", "_")
    path = parsed.path.strip("/").replace("/", "_") or "index"
    # Remove characters that are unsafe in filenames
    safe = re.sub(r"[^\w\-.]", "_", f"{host}_{path}")
    # Collapse multiple underscores
    safe = re.sub(r"_+", "_", safe).strip("_")
    return safe or "page"


async def _scroll_to_bottom(page) -> None:
    """Scroll incrementally to trigger lazy-loaded content, then scroll back to top."""
    await page.evaluate("""async () => {
        await new Promise(resolve => {
            let lastHeight = 0;
            let steps = 0;
            const maxSteps = 100;
            const maxDurationMs = 15000;
            const start = Date.now();

            const step = () => {
                window.scrollBy(0, window.innerHeight);
                const newHeight = document.body.scrollHeight;
                const reachedBottom = window.scrollY + window.innerHeight >= newHeight;
                const heightStable  = newHeight === lastHeight;
                const timeExceeded  = Date.now() - start >= maxDurationMs;
                const stepsExceeded = steps >= maxSteps;

                if ((reachedBottom && heightStable) || timeExceeded || stepsExceeded) {
                    resolve();
                } else {
                    lastHeight = newHeight;
                    steps += 1;
                    setTimeout(step, 150);
                }
            };
            step();
        });
    }""")
    await page.evaluate("window.scrollTo(0, 0)")
    await page.wait_for_timeout(400)


async def screenshot_url(
    page,
    url: str,
    output_dir: Path,
    quality: int,
    wait_ms: int,
    lazy_scroll: bool,
) -> tuple[str, bool, str]:
    """
    Navigate to url and save a full-page JPEG screenshot.
    Returns (filename, success, error_message).
    """
    filename = _url_to_filename(url) + ".jpg"
    dest = output_dir / filename
    try:
        response = await page.goto(url, wait_until="domcontentloaded", timeout=30_000)
        if response and response.status >= 400:
            return filename, False, f"HTTP {response.status}"

        if wait_ms > 0:
            await page.wait_for_timeout(wait_ms)

        if lazy_scroll:
            await _scroll_to_bottom(page)

        await page.screenshot(
            path=str(dest),
            full_page=True,
            type="jpeg",
            quality=quality,
        )
        return filename, True, ""
    except Exception as exc:
        return filename, False, str(exc)


async def run(args: argparse.Namespace) -> None:
    # Collect URLs
    urls: list[str] = []
    if args.urls:
        urls = [u.strip() for u in args.urls.split(",") if u.strip()]
    elif args.file:
        file_path = Path(args.file)
        if not file_path.exists():
            print(f"ERROR: URL file not found: {file_path}", file=sys.stderr)
            sys.exit(1)
        urls = [line.strip() for line in file_path.read_text().splitlines() if line.strip()]

    if not urls:
        print("ERROR: No URLs provided. Use --urls or --file.", file=sys.stderr)
        sys.exit(1)

    output_dir = Path(args.output)
    output_dir.mkdir(parents=True, exist_ok=True)

    print(f"Saving screenshots to: {output_dir.resolve()}")
    print(f"URLs to capture: {len(urls)}\n")

    from playwright.async_api import async_playwright

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)

        context_kwargs: dict = {
            "viewport": {"width": args.width, "height": args.height},
            "user_agent": "Mozilla/5.0 (compatible; ScreenshotBot/1.0)",
            "ignore_https_errors": True,
        }
        if args.basic_auth_user and args.basic_auth_pass:
            context_kwargs["http_credentials"] = {
                "username": args.basic_auth_user,
                "password": args.basic_auth_pass,
            }

        context = await browser.new_context(**context_kwargs)

        successes = 0
        failures  = 0

        for i, url in enumerate(urls, 1):
            page = await context.new_page()
            try:
                label = f"[{i}/{len(urls)}] {url}"
                print(f"  → {label}", end=" ", flush=True)
                filename, ok, err = await screenshot_url(
                    page,
                    url,
                    output_dir,
                    args.quality,
                    args.wait,
                    not args.no_lazy_scroll,
                )
                if ok:
                    print(f"✓  {filename}")
                    successes += 1
                else:
                    print(f"✗  {err}")
                    failures += 1
            finally:
                await page.close()

        await context.close()
        await browser.close()

    print(f"\nDone. {successes} succeeded, {failures} failed.")
    if failures:
        sys.exit(1)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Capture full-page screenshots of a list of URLs using Playwright.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )

    src = parser.add_mutually_exclusive_group(required=True)
    src.add_argument(
        "--urls",
        metavar="URL1,URL2,...",
        help="Comma-separated list of URLs to screenshot.",
    )
    src.add_argument(
        "--file",
        metavar="PATH",
        help="Path to a plain-text file with one URL per line.",
    )

    parser.add_argument(
        "--output", "-o",
        default="screenshots",
        metavar="DIR",
        help="Output folder for screenshots (default: screenshots).",
    )
    parser.add_argument("--width",   type=int, default=1280, help="Viewport width  (default: 1280).")
    parser.add_argument("--height",  type=int, default=800,  help="Viewport height (default: 800).")
    parser.add_argument("--quality", type=int, default=90,   help="JPEG quality 1-100 (default: 90).")
    parser.add_argument("--wait",    type=int, default=1500, help="Extra wait in ms after page load (default: 1500).")
    parser.add_argument(
        "--no-lazy-scroll",
        action="store_true",
        default=False,
        help="Skip scroll-to-bottom step (faster but may miss lazy-loaded content).",
    )
    parser.add_argument("--basic-auth-user", metavar="USER", help="HTTP Basic Auth username.")
    parser.add_argument("--basic-auth-pass", metavar="PASS", help="HTTP Basic Auth password.")

    args = parser.parse_args()

    if not (1 <= args.quality <= 100):
        parser.error("--quality must be between 1 and 100.")

    asyncio.run(run(args))


if __name__ == "__main__":
    main()
