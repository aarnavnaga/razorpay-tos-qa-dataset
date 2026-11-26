"""Capture and verify the Terms snapshot.

The shipped snapshot was captured on 2026-11-26 UTC by running annotate.js in a desktop
Chromium browser pane. ``capture()`` reproduces it with headless Chromium (Playwright).

Razorpay's Terms text is not committed to this repo (we don't redistribute it). What is
committed is ``data/snapshot/snapshot.lock.json``: the URL, capture time, markup hash and a
*content hash* over the parsed clauses. Markup can change between browsers or Framer
deploys without the wording changing, so the content hash is the pin that matters:
``verify()`` fails if any clause's wording changed, and lists which clauses moved.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

ANNOTATE_JS = Path(__file__).with_name("annotate.js")
TERMS_URL = "https://razorpay.com/terms/"


def capture(out_html: Path, url: str = TERMS_URL, timeout_ms: int = 90_000) -> dict:
    from playwright.sync_api import sync_playwright  # optional dependency

    js = ANNOTATE_JS.read_text()
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        page.goto(url, wait_until="networkidle", timeout=timeout_ms)
        page.wait_for_selector("text=PAYMENTS: TERMS AND CONDITIONS", timeout=timeout_ms)
        result = page.evaluate(js)
        browser.close()
    html = result.pop("annotated_html")
    digest = hashlib.sha256(html.encode("utf-8")).hexdigest()
    if result.get("annotated_html_sha256") and digest != result["annotated_html_sha256"]:
        raise RuntimeError("hash mismatch between browser and Python")
    out_html.parent.mkdir(parents=True, exist_ok=True)
    out_html.write_text(html, encoding="utf-8")
    result["annotated_html_sha256"] = digest
    result["capture_method"] = "playwright-chromium-headless"
    return result


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_lock(lock_path: Path, capture_meta: dict, html_path: Path, content_sha: str, n_clauses: int):
    lock = {
        "url": capture_meta.get("url", TERMS_URL),
        "banner_effective": capture_meta.get("banner_effective"),
        "captured_at_utc": capture_meta.get("fetched_at_utc") or capture_meta.get("annotated_fetched_at_utc"),
        "capture_method": capture_meta.get("capture_method", "desktop-chromium-browser-pane + src/rtq/annotate.js"),
        "annotated_html_sha256": file_sha256(html_path),
        "content_sha256": content_sha,
        "n_clauses": n_clauses,
    }
    lock_path.write_text(json.dumps(lock, indent=2) + "\n")
    return lock


def verify(lock_path: Path, html_path: Path, content_sha: str, clauses: list[dict], prev_index: Path | None = None):
    """Return (ok, message). Markup drift is a warning; wording drift is a failure."""
    lock = json.loads(lock_path.read_text())
    msgs = []
    if file_sha256(html_path) != lock["annotated_html_sha256"]:
        msgs.append("markup hash differs from lock (browser or deploy difference)")
    if content_sha != lock["content_sha256"]:
        msgs.append(f"CONTENT CHANGED: content_sha256 {content_sha[:12]} != locked {lock['content_sha256'][:12]}")
        if prev_index and prev_index.exists():
            old = {}
            for line in prev_index.read_text().splitlines():
                r = json.loads(line)
                old[r["id"]] = r["own_text"]
            new = {c["id"]: c["own_text"] for c in clauses}
            changed = sorted(k for k in new if k in old and new[k] != old[k])
            added = sorted(set(new) - set(old))
            removed = sorted(set(old) - set(new))
            msgs.append(f"changed={changed[:20]} added={added[:20]} removed={removed[:20]}")
        return False, "; ".join(msgs)
    return True, "; ".join(msgs) or "snapshot matches lock"
