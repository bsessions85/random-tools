"""
site_audit.py — Sitemap Crawler, Screenshot & Lighthouse Audit

Discovers every URL in a site's sitemap, visits each page with Playwright
(dismissing overlays, scrolling to trigger lazy content), captures a full-page
JPEG screenshot, runs a Lighthouse audit, and assembles everything into a PDF
— with a per-page score dashboard and a clickable screenshot thumbnail that
opens the full image stored in a screenshots/ sub-directory.

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
REQUIREMENTS
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
  pip install playwright requests
  playwright install chromium
  npm install -g lighthouse

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
USAGE
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
  # Auto-discover sitemap from site root
  python site_audit.py --url https://example.com

  # Provide sitemap URL directly
  python site_audit.py --sitemap https://example.com/sitemap.xml

  # Audit first 20 pages, mobile strategy
  python site_audit.py --url https://example.com --limit 20 --strategy mobile

  # Skip Lighthouse, dismiss overlays, keep HTML alongside PDF
  python site_audit.py --url https://example.com \\
      --skip-lighthouse --dismiss-overlays --keep-html

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
OUTPUT
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
  <output-dir>/
    screenshots/      Full-resolution JPEG screenshots (one per page)
    report.html       Intermediate HTML (deleted unless --keep-html)
    report.pdf        Final audit report

  Thumbnail links in the PDF open the full screenshot from the screenshots/
  sub-directory. Keep the output folder intact for links to work.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import html
import json
import re
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from urllib.parse import urljoin, urlparse
from xml.etree import ElementTree


# ── Data classes ──────────────────────────────────────────────────────────────

@dataclass
class Metric:
    label: str
    value: str
    score: float  # 0.0–1.0; -1.0 = N/A


@dataclass
class LighthouseResult:
    url: str
    performance: int = -1
    accessibility: int = -1
    best_practices: int = -1
    seo: int = -1
    metrics: list[Metric] = field(default_factory=list)
    error: str = ""


@dataclass
class PageResult:
    url: str
    screenshot_path: Path | None = None
    screenshot_error: str = ""
    lh: LighthouseResult | None = None


# ── Helpers ───────────────────────────────────────────────────────────────────

def _url_to_filename(url: str, used: set[str]) -> str:
    parsed = urlparse(url)
    host = parsed.netloc.replace(":", "_")
    segments = [s for s in parsed.path.split("/") if s]
    slug = segments[-1] if segments else "index"
    safe = re.sub(r"[^\w\-.]", "_", f"{host}_{slug}")
    base = re.sub(r"_+", "_", safe).strip("_") or "page"
    name = base
    i = 2
    while name in used:
        name = f"{base}_{i}"
        i += 1
    used.add(name)
    return name


def _ensure_scheme(url: str) -> str:
    if not re.match(r"^https?://", url):
        return "https://" + url
    return url


# ── Sitemap discovery ─────────────────────────────────────────────────────────

_SM_NS = "http://www.sitemaps.org/schemas/sitemap/0.9"
_MAX_SITEMAP_DEPTH = 4


def _http_get(url: str, timeout: int = 20) -> str:
    import requests
    r = requests.get(
        url,
        timeout=timeout,
        headers={
            "User-Agent": "Mozilla/5.0 (compatible; SiteAudit/1.0)",
            "Accept-Encoding": "gzip, deflate",
        },
        allow_redirects=True,
    )
    r.raise_for_status()
    return r.text


def _parse_sitemap(xml_text: str, depth: int = 0) -> list[str]:
    """Parse sitemap XML; recurse into sitemap index files."""
    if depth > _MAX_SITEMAP_DEPTH:
        return []
    try:
        root = ElementTree.fromstring(xml_text)
    except ElementTree.ParseError:
        return []

    tag = root.tag.split("}")[-1] if "}" in root.tag else root.tag

    if tag == "sitemapindex":
        urls: list[str] = []
        for loc in root.findall(f".//{{{_SM_NS}}}loc"):
            child = (loc.text or "").strip()
            if child:
                try:
                    urls.extend(_parse_sitemap(_http_get(child), depth + 1))
                except Exception as e:
                    print(f"  [warn] child sitemap {child}: {e}", file=sys.stderr)
        return urls

    return [
        (loc.text or "").strip()
        for loc in root.findall(f".//{{{_SM_NS}}}loc")
        if (loc.text or "").strip()
    ]


def load_urls_from_csv(csv_path: str) -> list[str]:
    """Read URLs from a CSV file. Accepts a 'url' header column or bare URLs one-per-line."""
    urls: list[str] = []
    with open(csv_path, newline="", encoding="utf-8-sig") as f:
        lines = [ln.strip() for ln in f if ln.strip()]

    if not lines:
        return []

    first = lines[0].lower()

    # Multi-column CSV: first line is a header containing a URL-like column name
    if any(first == h or first.startswith(h + ",") or ("," + h) in first
           for h in ("url", "urls", "address", "link")):
        reader = csv.DictReader(iter(lines))
        url_key = next(
            (k for k in (reader.fieldnames or []) if k.strip().lower() in ("url", "urls", "address", "link")),
            None,
        )
        for row in reader:
            val = (row.get(url_key) or "").strip() if url_key else ""
            if val and re.match(r"^https?://", val):
                urls.append(val)
    else:
        # Plain list or CSV where first column contains URLs
        for line in lines:
            # Take only the first comma-separated token in case there are extra columns
            val = line.split(",")[0].strip()
            if val and re.match(r"^https?://", val):
                urls.append(val)

    return list(dict.fromkeys(urls))  # deduplicate, preserve order


def discover_urls(site_url: str, sitemap_url: str | None) -> list[str]:
    """Return deduplicated page URLs from the sitemap."""
    if sitemap_url:
        candidates = [sitemap_url]
    else:
        parsed = urlparse(site_url)
        base = f"{parsed.scheme}://{parsed.netloc}"
        candidates = []
        try:
            for line in _http_get(f"{base}/robots.txt").splitlines():
                if line.lower().startswith("sitemap:"):
                    candidates.append(line.split(":", 1)[1].strip())
        except Exception:
            pass
        if not candidates:
            candidates = [
                urljoin(base, p)
                for p in ["/sitemap.xml", "/sitemap_index.xml", "/sitemap/sitemap.xml"]
            ]

    for candidate in candidates:
        try:
            xml = _http_get(candidate)
            urls = _parse_sitemap(xml)
            if urls:
                print(f"  Sitemap: {candidate} → {len(urls)} URL(s)")
                return list(dict.fromkeys(u for u in urls if u))
        except Exception as e:
            print(f"  [warn] {candidate}: {e}", file=sys.stderr)

    return []


# ── Lighthouse ────────────────────────────────────────────────────────────────

_LH_AUDITS = [
    ("first-contentful-paint",   "FCP"),
    ("largest-contentful-paint", "LCP"),
    ("total-blocking-time",      "TBT"),
    ("cumulative-layout-shift",  "CLS"),
    ("speed-index",              "Speed Index"),
    ("interactive",              "TTI"),
    ("server-response-time",     "TTFB"),
]


def run_lighthouse(
    url: str,
    strategy: str = "desktop",
    lh_path: str = "lighthouse",
) -> LighthouseResult:
    result = LighthouseResult(url=url)
    cmd = [
        lh_path, url,
        "--output=json",
        "--output-path=stdout",
        "--quiet",
        "--chrome-flags=--headless=new --no-sandbox --disable-dev-shm-usage",
    ]
    if strategy == "desktop":
        cmd.append("--preset=desktop")
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        if proc.returncode != 0:
            result.error = proc.stderr.strip() or f"lighthouse exited with code {proc.returncode}"
            return result
        data = json.loads(proc.stdout)
        cats = data.get("categories", {})

        def cat_score(key: str) -> int:
            s = cats.get(key, {}).get("score")
            return round(s * 100) if s is not None else -1

        result.performance    = cat_score("performance")
        result.accessibility  = cat_score("accessibility")
        result.best_practices = cat_score("best-practices")
        result.seo            = cat_score("seo")

        audits = data.get("audits", {})
        for audit_id, label in _LH_AUDITS:
            audit = audits.get(audit_id, {})
            s = audit.get("score")
            result.metrics.append(Metric(
                label=label,
                value=audit.get("displayValue", "—"),
                score=float(s) if s is not None else -1.0,
            ))
    except subprocess.TimeoutExpired:
        result.error = "lighthouse timed out"
    except Exception as exc:
        result.error = str(exc)
    return result


# ── Login helper ─────────────────────────────────────────────────────────────

async def load_login_state(login_script: str, args: argparse.Namespace) -> dict:
    """Run the login script once and return the captured browser storage state.

    The script file must define:  async def login(page) -> None
    After login() returns, cookies + localStorage are saved and reused for
    every page visit in the audit.
    """
    import importlib.util

    spec = importlib.util.spec_from_file_location("_login_script", login_script)
    if spec is None or spec.loader is None:
        raise ValueError(f"Cannot load login script: {login_script}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)  # type: ignore[union-attr]

    if not hasattr(mod, "login") or not asyncio.iscoroutinefunction(mod.login):
        raise ValueError(
            f"{login_script} must define:  async def login(page) -> None"
        )

    from playwright.async_api import async_playwright

    print(f"  Running login script: {login_script}", flush=True)
    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=True,
            args=["--disable-features=Translate"],
        )
        context = await browser.new_context(
            viewport={"width": args.width, "height": args.height},
        )
        page = await context.new_page()
        await mod.login(page)
        state = await context.storage_state()
        await browser.close()

    n_cookies = len(state.get("cookies", []))
    print(f"  Login complete — {n_cookies} cookie(s) captured")
    return state


# ── Playwright helpers ────────────────────────────────────────────────────────

async def _scroll_to_bottom(page) -> None:
    await page.evaluate("""async () => {
        await new Promise(resolve => {
            let last = 0, steps = 0;
            const start = Date.now();
            const tick = () => {
                window.scrollBy(0, window.innerHeight);
                const h = document.body.scrollHeight;
                if ((window.scrollY + window.innerHeight >= h && h === last)
                        || Date.now() - start >= 15000 || steps >= 100) {
                    resolve();
                } else { last = h; steps++; setTimeout(tick, 150); }
            };
            tick();
        });
    }""")
    await page.evaluate("window.scrollTo(0, 0)")
    await page.wait_for_timeout(2000)


async def _dismiss_overlays(page, selectors: list[str] | None = None) -> None:
    all_sel = (selectors or []) + [
        "button[aria-label*='close' i]", "button[aria-label*='dismiss' i]",
        "button[aria-label*='decline' i]", "[role='dialog'] button[aria-label*='close' i]",
        "button:has-text('Accept all')", "button:has-text('Accept All')",
        "button:has-text('Accept cookies')", "button:has-text('Accept Cookies')",
        "button:has-text('Allow all')", "button:has-text('Allow All')",
        "button:has-text('Agree')", "button:has-text('I agree')",
        "button:has-text('I Accept')", "button:has-text('OK')",
        "button:has-text('Got it')", "button:has-text('Got It')",
        "button:has-text('×')", "button:has-text('✕')",
        "button:has-text('Close')", "button:has-text('No thanks')",
        "button:has-text('No Thanks')", "button:has-text('Maybe later')",
    ]
    for sel in all_sel:
        try:
            el = page.locator(sel).first
            if await el.is_visible():
                await el.click(timeout=1_000)
                await page.wait_for_timeout(300)
        except Exception:
            pass


async def audit_pages(
    urls: list[str],
    ss_dir: Path,
    args: argparse.Namespace,
    used_names: set[str],
    storage_state: dict | None = None,
) -> list[PageResult]:
    from playwright.async_api import async_playwright

    results: list[PageResult] = []
    print(f"\nAuditing {len(urls)} page(s)…")

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context_kwargs: dict = dict(
            viewport={"width": args.width, "height": args.height},
        )
        if storage_state is not None:
            context_kwargs["storage_state"] = storage_state
        context = await browser.new_context(**context_kwargs)
        await context.add_init_script(
            "Object.defineProperty(navigator, 'webdriver', {get: () => undefined})"
        )

        for i, url in enumerate(urls, 1):
            print(f"  [{i}/{len(urls)}] {url}")
            page_result = PageResult(url=url)

            # Screenshot
            if not args.skip_screenshots:
                page = await context.new_page()
                await page.goto("about:blank")
                dest = ss_dir / (_url_to_filename(url, used_names) + ".jpg")
                try:
                    print(f"    screenshot…", end=" ", flush=True)
                    resp = await page.goto(url, wait_until="load", timeout=60_000)
                    if resp and resp.status >= 400:
                        print(f"✗ HTTP {resp.status}")
                        page_result.screenshot_error = f"HTTP {resp.status}"
                    else:
                        if args.wait > 0:
                            await page.wait_for_timeout(args.wait)
                        if args.dismiss_overlays or args.overlay_selector:
                            await _dismiss_overlays(page, args.overlay_selector)
                        await _scroll_to_bottom(page)
                        # Wait for any lazy-loaded images/content triggered by scrolling
                        try:
                            await page.wait_for_load_state("networkidle", timeout=10_000)
                        except Exception:
                            pass
                        await page.screenshot(path=str(dest), full_page=True, type="jpeg", quality=85)
                        page_result.screenshot_path = dest
                        print(f"✓ {dest.name}")
                except Exception as exc:
                    print(f"✗ {exc}")
                    page_result.screenshot_error = str(exc)
                finally:
                    await page.close()

            # Lighthouse (runs its own Chrome instance against the live URL)
            if not args.skip_lighthouse:
                print(f"    lighthouse ({args.strategy})…", end=" ", flush=True)
                lh = run_lighthouse(url, args.strategy, args.lighthouse_path or "lighthouse")
                page_result.lh = lh
                if lh.error:
                    print(f"✗ {lh.error}")
                else:
                    perf = lh.performance
                    c = "\033[92m" if perf >= 90 else "\033[93m" if perf >= 50 else "\033[91m"
                    print(f"✓  perf={c}{perf}\033[0m  a11y={lh.accessibility}  seo={lh.seo}")

            results.append(page_result)

        await context.close()
        await browser.close()

    return results


# ── HTML report ───────────────────────────────────────────────────────────────

def _score_color(score: int | float, pct: bool = True) -> str:
    v = score if pct else score * 100
    if v < 0:   return "#9ca3af"
    if v >= 90: return "#0cce6b"
    if v >= 50: return "#ffa400"
    return "#ff4e42"


def _badge(label: str, score: int) -> str:
    c = _score_color(score)
    text = str(score) if score >= 0 else "N/A"
    return (
        f'<div class="badge" style="border-color:{c}">'
        f'<div class="bscore" style="color:{c}">{text}</div>'
        f'<div class="blabel">{label}</div>'
        f'</div>'
    )


def build_html_report(
    results: list[PageResult],
    output_dir: Path,
    site_url: str,
    strategy: str,
) -> Path:
    generated = datetime.now().strftime("%B %d, %Y at %H:%M")
    sections: list[str] = []

    for result in results:
        url_safe = html.escape(result.url)

        # Screenshot column
        if result.screenshot_path and result.screenshot_path.exists():
            rel = result.screenshot_path.relative_to(output_dir).as_posix()
            rel_safe = html.escape(rel)
            ss_html = (
                f'<img src="{rel_safe}" alt="Screenshot" class="thumb">'
                f'<p class="ss-filename">screenshots/{html.escape(result.screenshot_path.name)}</p>'
            )
        elif result.screenshot_error:
            ss_html = f'<p class="no-data">✗ {html.escape(result.screenshot_error)}</p>'
        else:
            ss_html = '<p class="no-data">Screenshot skipped</p>'

        # Lighthouse column
        if result.lh is None:
            lh_html = '<p class="no-data">Lighthouse skipped</p>'
        elif result.lh.error:
            lh_html = f'<p class="err">Lighthouse error: {html.escape(result.lh.error)}</p>'
        else:
            lh = result.lh
            badges = "".join([
                _badge("Performance",    lh.performance),
                _badge("Accessibility",  lh.accessibility),
                _badge("Best Practices", lh.best_practices),
                _badge("SEO",            lh.seo),
            ])
            rows = "".join(
                f'<tr><td>{html.escape(m.label)}</td>'
                f'<td style="color:{_score_color(m.score, False)};font-weight:600">'
                f'{html.escape(m.value)}</td></tr>'
                for m in lh.metrics
            )
            lh_html = (
                f'<div class="badges">{badges}</div>'
                f'<table class="mtable">'
                f'<thead><tr><th>Metric</th><th>Value</th></tr></thead>'
                f'<tbody>{rows}</tbody>'
                f'</table>'
            )

        sections.append(f"""
<section class="page-entry">
  <div class="page-header"><a href="{url_safe}">{url_safe}</a></div>
  <div class="page-body">
    <div class="col-lh">
      <div class="col-title">Lighthouse &mdash; {strategy}</div>
      {lh_html}
    </div>
    <div class="col-ss">
      <div class="col-title">Screenshot</div>
      {ss_html}
    </div>
  </div>
</section>""")

    page_count = len(results)
    site_safe = html.escape(site_url)

    html_doc = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<title>Site Audit &mdash; {site_safe}</title>
<style>
* {{ box-sizing: border-box; margin: 0; padding: 0; }}
@page {{ margin: 1cm; }}
body {{
  font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', system-ui, sans-serif;
  font-size: 13px; color: #111827; background: #f3f4f6;
}}
header {{
  background: #111827; color: #fff;
  padding: 28px 40px; margin-bottom: 24px;
}}
header h1 {{ font-size: 20px; font-weight: 700; margin-bottom: 4px; }}
header p {{ color: #9ca3af; font-size: 12px; }}
main {{ max-width: 1080px; margin: 0 auto 40px; padding: 0 20px; }}
.page-entry {{
  background: #fff; border-radius: 8px;
  box-shadow: 0 1px 3px rgba(0,0,0,.1);
  margin-bottom: 24px; overflow: hidden;
  page-break-inside: avoid;
}}
.page-header {{
  padding: 11px 20px; background: #eff6ff;
  border-bottom: 1px solid #dbeafe;
  font-size: 13px; font-weight: 600;
}}
.page-header a {{
  color: #1d4ed8; text-decoration: none; word-break: break-all;
}}
.page-header a:hover {{ text-decoration: underline; }}
.page-body {{
  display: grid; grid-template-columns: 1fr 260px;
}}
.col-lh {{
  padding: 16px 20px; border-right: 1px solid #f0f0f0;
}}
.col-ss {{ padding: 16px; }}
.col-title {{
  font-size: 11px; font-weight: 600;
  text-transform: uppercase; letter-spacing: .06em;
  color: #6b7280; margin-bottom: 12px;
}}
.badges {{ display: flex; gap: 10px; flex-wrap: wrap; margin-bottom: 16px; }}
.badge {{
  border: 3px solid; border-radius: 8px;
  padding: 8px 12px; text-align: center; min-width: 76px;
}}
.bscore {{ font-size: 26px; font-weight: 800; line-height: 1; }}
.blabel {{
  font-size: 10px; color: #6b7280;
  margin-top: 3px; text-transform: uppercase; letter-spacing: .04em;
}}
.mtable {{ width: 100%; border-collapse: collapse; font-size: 12px; }}
.mtable th {{
  text-align: left; padding: 5px 8px;
  background: #f9fafb; color: #6b7280;
  font-size: 11px; text-transform: uppercase;
}}
.mtable td {{ padding: 5px 8px; border-top: 1px solid #f3f4f6; }}
.thumb {{
  width: 100%; height: auto; display: block;
  border: 1px solid #e5e7eb; border-radius: 4px;
}}
.ss-filename {{
  font-size: 10px; color: #6b7280; margin-top: 5px;
  text-align: center; font-family: monospace; word-break: break-all;
}}
.no-data {{ color: #9ca3af; font-size: 12px; padding: 20px 0; text-align: center; }}
.err {{
  color: #dc2626; font-size: 12px;
  padding: 8px; background: #fef2f2; border-radius: 4px;
}}
@media print {{
  body {{ background: white; }}
  header {{ margin-bottom: 16px; }}
  .page-entry {{
    box-shadow: none; border: 1px solid #e5e7eb;
    page-break-inside: avoid; break-inside: avoid;
  }}
  .page-entry + .page-entry {{
    page-break-before: always; break-before: page;
  }}
}}
</style>
</head>
<body>
<header>
  <h1>Site Audit Report</h1>
  <p>{site_safe} &mdash; {generated} &mdash; {page_count} page(s)</p>
</header>
<main>
{"".join(sections)}
</main>
</body>
</html>"""

    out = output_dir / "report.html"
    out.write_text(html_doc, encoding="utf-8")
    return out


# ── PDF generation ────────────────────────────────────────────────────────────

async def render_pdf(html_path: Path, pdf_path: Path) -> None:
    from playwright.async_api import async_playwright

    pdf_width = 1200  # px — matches the HTML layout width
    margin    = 24    # px — top/bottom/left/right

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page(viewport={"width": pdf_width, "height": 900})
        await page.goto(html_path.resolve().as_uri(), wait_until="networkidle")

        # Measure the tallest .page-entry so every page is the same height
        max_section_h = await page.evaluate("""() => {
            let max = 0;
            for (const el of document.querySelectorAll('.page-entry'))
                max = Math.max(max, el.scrollHeight);
            return Math.ceil(max);
        }""")

        page_h = max_section_h + 100 + margin * 2

        await page.pdf(
            path=str(pdf_path),
            width=f"{pdf_width}px",
            height=f"{page_h}px",
            print_background=True,
            margin={
                "top":    f"{margin}px",
                "bottom": f"{margin}px",
                "left":   f"{margin}px",
                "right":  f"{margin}px",
            },
        )
        await browser.close()


# ── Orchestration ─────────────────────────────────────────────────────────────

async def run(args: argparse.Namespace) -> None:
    site_url = _ensure_scheme(args.url) if args.url else ""
    sitemap_url = args.sitemap

    if args.csv:
        print(f"\nLoading URLs from {args.csv}…")
        urls = load_urls_from_csv(args.csv)
        if not urls:
            print("ERROR: No valid URLs found in CSV.", file=sys.stderr)
            sys.exit(1)
        source_label = args.csv
    else:
        print(f"\nDiscovering URLs from {site_url or sitemap_url}…")
        urls = discover_urls(site_url, sitemap_url)
        if not urls:
            print("ERROR: No URLs found in sitemap.", file=sys.stderr)
            sys.exit(1)
        source_label = site_url or sitemap_url or ""

    if args.limit:
        urls = urls[: args.limit]
    print(f"  Auditing {len(urls)} URL(s)")

    # Output directories
    domain = (
        urlparse(urls[0])
        .netloc.replace(":", "_")
        .lstrip("www.")
    )
    default_out = f"audit_{domain}_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
    out_dir = Path(args.output or default_out)
    ss_dir = out_dir / "screenshots"
    ss_dir.mkdir(parents=True, exist_ok=True)
    print(f"  Output: {out_dir.resolve()}")

    used_names: set[str] = set()

    # Optional login — run once, reuse session for all pages
    storage_state: dict | None = None
    if args.login_script:
        print("\nLogging in…")
        storage_state = await load_login_state(args.login_script, args)

    # Screenshot + Lighthouse in one pass
    page_results = await audit_pages(urls, ss_dir, args, used_names, storage_state)

    # HTML report
    print("\nGenerating report…")
    html_path = build_html_report(
        page_results, out_dir, source_label, args.strategy
    )
    print(f"  HTML: {html_path}")

    # PDF
    if not args.no_pdf:
        pdf_path = out_dir / "report.pdf"
        print(f"  PDF:  {pdf_path}", end=" ", flush=True)
        await render_pdf(html_path, pdf_path)
        print("✓")
        if not args.keep_html:
            html_path.unlink()

    print(f"\nDone. Output: {out_dir.resolve()}")


# ── CLI ───────────────────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(
        description="Crawl a sitemap, screenshot every page, run Lighthouse, and produce a PDF report.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )

    src = parser.add_mutually_exclusive_group(required=True)
    src.add_argument("--url",     metavar="URL",  help="Site root URL (sitemap auto-discovered via robots.txt).")
    src.add_argument("--sitemap", metavar="URL",  help="Direct URL to sitemap.xml.")
    src.add_argument("--csv",     metavar="FILE", help="CSV file of URLs to audit (one per row; 'url' column header optional).")

    parser.add_argument("--output", "-o", metavar="DIR",
                        help="Output directory (default: audit_<domain>_<timestamp>).")
    parser.add_argument("--login-script", metavar="FILE",
                        help="Python file defining  async def login(page)  run once to authenticate; session is reused for all pages.")

    # Screenshot options
    parser.add_argument("--width",   type=int, default=1280, help="Viewport width (default: 1280).")
    parser.add_argument("--height",  type=int, default=800,  help="Viewport height (default: 800).")
    parser.add_argument("--wait",    type=int, default=2500, metavar="MS",
                        help="Extra wait in ms after page load (default: 2500).")
    parser.add_argument("--dismiss-overlays", action="store_true",
                        help="Attempt to dismiss cookie banners and popups.")
    parser.add_argument("--overlay-selector", action="append", metavar="SEL", dest="overlay_selector",
                        help="Custom overlay close selector (may be repeated).")
    parser.add_argument("--skip-screenshots", action="store_true",
                        help="Skip screenshot capture entirely.")

    # Lighthouse options
    parser.add_argument("--strategy", choices=["desktop", "mobile"], default="desktop",
                        help="Lighthouse strategy (default: desktop).")
    parser.add_argument("--lighthouse-path", metavar="PATH",
                        help="Path to lighthouse binary (default: lighthouse from PATH).")
    parser.add_argument("--skip-lighthouse", action="store_true",
                        help="Skip Lighthouse audits entirely.")

    # Filter
    parser.add_argument("--limit", type=int, metavar="N",
                        help="Maximum number of URLs to audit.")

    # Output
    parser.add_argument("--keep-html", action="store_true",
                        help="Keep intermediate report.html after PDF generation.")
    parser.add_argument("--no-pdf", action="store_true",
                        help="Skip PDF generation (HTML report only).")

    args = parser.parse_args()
    asyncio.run(run(args))


if __name__ == "__main__":
    main()
