# Site Audit Tool

Crawls every page in a website's sitemap, captures a full-page screenshot of each page, runs a Lighthouse performance audit, and compiles everything into a PDF report with scores and thumbnails.

---

## What You'll Get

```
audit_example.com_20260318_120000/
  screenshots/          Full-resolution JPEG screenshots (one per page)
  report.html           Intermediate HTML file (deleted by default)
  report.pdf            Final audit report
```

Each page in the PDF shows:
- **Performance, Accessibility, Best Practices, and SEO scores** (0–100)
- **Web vitals** — FCP, LCP, TBT, CLS, Speed Index, TTI, TTFB
- **Screenshot thumbnail** that links to the full-resolution image

---

## Prerequisites

You need three things installed before running this tool.

### 1. Python 3.9 or later

Check if you have it:
```
python3 --version
```

If you don't have Python, download it from [python.org](https://www.python.org/downloads/).

### 2. Node.js (for Lighthouse)

Check if you have it:
```
node --version
```

If not, download from [nodejs.org](https://nodejs.org/).

### 3. Google Chrome or Chromium

Lighthouse and the screenshot tool both use Chrome. If you don't already have Chrome installed, Chromium will be installed automatically in a later step.

---

## Installing Dependencies

Run these commands once, in order.

**Step 1 — Install Python libraries:**
```
pip3 install playwright requests
```

**Step 2 — Install the Chromium browser for Playwright:**
```
playwright install chromium
```

**Step 3 — Install Lighthouse:**
```
npm install -g lighthouse
```

**Verify everything works:**
```
lighthouse --version
python3 -c "import playwright; print('playwright ok')"
```

---

## Running the Tool

Open a terminal, navigate to the folder containing `site_audit.py`, and run one of the commands below.

### Basic usage — audit an entire site

Provide the site's homepage URL and the tool will auto-discover the sitemap:

```
python3 site_audit.py --url https://example.com
```

### Provide the sitemap URL directly

Use this if the site doesn't advertise its sitemap in `robots.txt`:

```
python3 site_audit.py --sitemap https://example.com/sitemap.xml
```

### Audit a specific list of URLs from a CSV file

Your CSV file can have a column named `url`, `urls`, `address`, or `link` — or just be a plain list of URLs, one per line:

```
python3 site_audit.py --csv my_urls.csv
```

---

## All Options

### Source (required — pick one)

| Option | Description |
|--------|-------------|
| `--url URL` | Site root URL. The sitemap is found automatically via `robots.txt`. |
| `--sitemap URL` | Direct URL to a `sitemap.xml` file. |
| `--csv FILE` | Path to a CSV file containing URLs to audit. |

### Output

| Option | Description |
|--------|-------------|
| `--output DIR` / `-o DIR` | Folder to save results (default: `audit_<domain>_<timestamp>`). |
| `--keep-html` | Keep the intermediate `report.html` file after the PDF is created. |
| `--no-pdf` | Skip PDF generation and only produce the HTML report. |

### Filtering

| Option | Description |
|--------|-------------|
| `--limit N` | Only audit the first N pages from the sitemap. Useful for a quick test run. |

### Screenshot options

| Option | Description |
|--------|-------------|
| `--width PX` | Browser viewport width in pixels (default: `1280`). |
| `--height PX` | Browser viewport height in pixels (default: `800`). |
| `--wait MS` | Extra time in milliseconds to wait after the page loads before taking the screenshot (default: `2500`). Increase this for slow or animation-heavy pages. |
| `--dismiss-overlays` | Automatically try to close cookie banners, popups, and consent dialogs. |
| `--overlay-selector SEL` | A custom CSS selector for a close button to click. Can be repeated for multiple selectors. |
| `--skip-screenshots` | Skip screenshots entirely (Lighthouse only). |

### Lighthouse options

| Option | Description |
|--------|-------------|
| `--strategy desktop\|mobile` | Run Lighthouse as a desktop or mobile device (default: `desktop`). |
| `--lighthouse-path PATH` | Full path to the `lighthouse` binary, if it's not on your system PATH. |
| `--skip-lighthouse` | Skip Lighthouse audits entirely (screenshots only). |

### Authentication

| Option | Description |
|--------|-------------|
| `--login-script FILE` | Path to a Python script that logs in to the site. The session is captured once and reused for all pages. See [Auditing Pages Behind a Login](#auditing-pages-behind-a-login). |

---

## Example Commands

**Quick test — first 5 pages only:**
```
python3 site_audit.py --url https://example.com --limit 5
```

**Mobile audit:**
```
python3 site_audit.py --url https://example.com --strategy mobile
```

**Skip Lighthouse (screenshots only):**
```
python3 site_audit.py --url https://example.com --skip-lighthouse
```

**Skip screenshots (Lighthouse scores only):**
```
python3 site_audit.py --url https://example.com --skip-screenshots
```

**Save results to a specific folder:**
```
python3 site_audit.py --url https://example.com --output my_audit
```

**Dismiss cookie banners and keep the HTML report:**
```
python3 site_audit.py --url https://example.com --dismiss-overlays --keep-html
```

**Audit from a CSV, mobile strategy, first 20 pages:**
```
python3 site_audit.py --csv pages.csv --strategy mobile --limit 20
```

**Generate HTML only (no PDF):**
```
python3 site_audit.py --url https://example.com --no-pdf
```

---

## Auditing Pages Behind a Login

If the site requires a username and password, create a Python script that performs the login. Here's a template:

```python
# login.py
async def login(page):
    await page.goto("https://example.com/login")
    await page.fill("#username", "your-username")
    await page.fill("#password", "your-password")
    await page.click("button[type=submit]")
    await page.wait_for_url("**/dashboard**")  # wait for redirect after login
```

Then run the audit with:
```
python3 site_audit.py --url https://example.com --login-script login.py
```

The login runs once. The session cookies are saved and reused for every page in the audit.

---

## Tips

- **Large sites:** Use `--limit` first to test your setup on a few pages before running a full audit.
- **Slow sites:** Increase `--wait` (e.g. `--wait 5000`) if screenshots are cutting off before content loads.
- **PDF links:** The thumbnail images in the PDF link to files in the `screenshots/` folder. Keep the entire output folder together for the links to work.
- **Mobile vs. desktop:** Lighthouse scores can differ significantly between strategies. Run both to get a complete picture.
