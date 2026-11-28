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


def page_text_sha256(html_path: Path) -> str:
    """Hash of the Terms' visible wording only: independent of markup and of our parser."""
    from bs4 import BeautifulSoup, Comment

    from .textnorm import clean

    soup = BeautifulSoup(html_path.read_text(encoding="utf-8"), "lxml")
    for c in soup.find_all(string=lambda t: isinstance(t, Comment)):
        c.extract()
    return hashlib.sha256(clean(soup.get_text(" ")).encode()).hexdigest()


def write_lock(lock_path: Path, capture_meta: dict, html_path: Path, parse_sha: str, n_clauses: int):
    lock = {
        "url": capture_meta.get("url", TERMS_URL),
        "banner_effective": capture_meta.get("banner_effective"),
        "captured_at_utc": capture_meta.get("fetched_at_utc"),
        "capture_method": capture_meta.get("capture_method"),
        "annotate_js_sha256": capture_meta.get("annotate_js_sha256"),
        "annotated_html_sha256": file_sha256(html_path),
        "page_text_sha256": page_text_sha256(html_path),
        "parse_sha256": parse_sha,
        "n_clauses": n_clauses,
        "_explain": {
            "page_text_sha256": "the Terms' wording. Changes only if Razorpay edits the text.",
            "parse_sha256": "hash of (clause id, clause text) from our parser. Changes if the wording OR the parser changes.",
            "annotated_html_sha256": "exact markup. Can differ across browsers or Framer redeploys without wording changes.",
        },
    }
    lock_path.write_text(json.dumps(lock, indent=2) + "\n")
    return lock


def verify(lock_path: Path, html_path: Path, parse_sha: str, clauses: list[dict], catalog_path: Path | None = None) -> dict:
    """Classify the current snapshot against the lock: ok | markup_only | parser_changed | wording_changed."""
    lock = json.loads(lock_path.read_text())
    out = {"status": "ok", "messages": [], "changed": [], "added": [], "removed": []}
    if file_sha256(html_path) != lock["annotated_html_sha256"]:
        out["status"] = "markup_only"
        out["messages"].append("markup differs from the lock (browser/deploy difference)")
    wording_same = page_text_sha256(html_path) == lock["page_text_sha256"]
    if not wording_same:
        out["status"] = "wording_changed"
        out["messages"].append("Razorpay's wording differs from the locked snapshot")
    elif parse_sha != lock["parse_sha256"]:
        out["status"] = "parser_changed"
        out["messages"].append("wording is identical but the parser output changed (code change): review tests, then --update-lock")
    if out["status"] in ("wording_changed", "parser_changed") and catalog_path and catalog_path.exists():
        old = {}
        for line in catalog_path.read_text().splitlines():
            r = json.loads(line)
            old[r["id"]] = r.get("text_sha256")
        new = {c["id"]: hashlib.sha256(c["own_text"].encode()).hexdigest() for c in clauses}
        out["changed"] = sorted(k for k in new if k in old and new[k] != old[k])
        out["added"] = sorted(set(new) - set(old))
        out["removed"] = sorted(set(old) - set(new))
    return out
