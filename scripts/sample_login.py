"""
sample_login.py — Example login script for site_audit.py --login-script

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
HOW IT WORKS
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
site_audit.py launches a throwaway browser context, calls login(page) once,
then captures all cookies and storage set during that session.  Every page
visit in the audit reuses those cookies automatically — no re-login needed.

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
REQUIREMENTS
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Your file MUST define exactly this coroutine:

    async def login(page) -> None

`page` is a Playwright Page object.  Navigate, fill forms, click buttons,
wait for redirects — anything you can do in a normal Playwright script.
When the function returns, the session state is captured.

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
USAGE
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
  python site_audit.py --url https://example.com --login-script sample_login.py
  python site_audit.py --csv urls.csv --login-script my_login.py

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
TIPS
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
- Use wait_for_url() or wait_for_selector() after submitting — don't just
  click and return, or the session may be captured before auth completes.
- Store credentials in environment variables, not in this file.
- If the site uses an OAuth/SSO redirect flow, just follow each redirect
  with further goto() and fill() calls until you land on an authenticated page.
- If login requires solving a CAPTCHA, consider using a pre-exported
  Playwright storage state file instead (see the commented example below).
"""

import os


# ── Example 1: Standard username/password form ────────────────────────────────

async def login(page) -> None:
    # Navigate to the login page
    await page.goto("https://example.com/login")

    # Fill credentials (prefer environment variables over hardcoded values)
    await page.fill("#username", os.environ.get("AUDIT_USER", "your-username"))
    await page.fill("#password", os.environ.get("AUDIT_PASS", "your-password"))

    # Submit and wait until the browser has landed on an authenticated page
    await page.click("button[type='submit']")
    await page.wait_for_url("**/dashboard**", timeout=15_000)


# ── Example 2: Login form identified by name attributes ───────────────────────
#
# async def login(page) -> None:
#     await page.goto("https://example.com/sign-in")
#     await page.fill("input[name='email']",    os.environ["AUDIT_USER"])
#     await page.fill("input[name='password']", os.environ["AUDIT_PASS"])
#     await page.click("input[type='submit']")
#     # Wait for an element that only appears when authenticated
#     await page.wait_for_selector(".user-avatar", timeout=15_000)


# ── Example 3: Multi-step login (email first, then password on next screen) ───
#
# async def login(page) -> None:
#     await page.goto("https://example.com/login")
#     await page.fill("input[type='email']", os.environ["AUDIT_USER"])
#     await page.click("button:has-text('Continue')")
#     await page.wait_for_selector("input[type='password']")
#     await page.fill("input[type='password']", os.environ["AUDIT_PASS"])
#     await page.click("button[type='submit']")
#     await page.wait_for_url("**/home**", timeout=15_000)


# ── Example 4: Load a pre-exported Playwright storage state file ──────────────
#
# If you already have a saved session (e.g. exported via `playwright codegen`
# or `context.storage_state(path="state.json")`), you can inject it directly
# by setting the cookies/origins yourself, avoiding the need to log in at all:
#
# import json
#
# async def login(page) -> None:
#     state = json.loads(Path("state.json").read_text())
#     await page.context.add_cookies(state["cookies"])
#     # localStorage entries are set per-origin via JavaScript
#     for origin_entry in state.get("origins", []):
#         await page.goto(origin_entry["origin"])
#         for item in origin_entry.get("localStorage", []):
#             await page.evaluate(
#                 "([k, v]) => localStorage.setItem(k, v)",
#                 [item["name"], item["value"]],
#             )
