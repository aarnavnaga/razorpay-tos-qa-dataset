"""annotate.js must record CSS-rendered list markers. Runs only where Chromium is installed."""
import pytest

pw = pytest.importorskip("playwright.sync_api")

HTML = """<html><head><style>
ol.alpha { list-style-type: lower-alpha; }
ol.roman { list-style-type: lower-roman; }
li::before { content: counter(list-item) "."; }
ol.alpha > li::before { content: counter(list-item, lower-alpha) "."; }
</style></head><body><section>
<h3><strong>PAYMENTS: TERMS AND CONDITIONS</strong></h3>
<ol start="3"><li><h4>REFUNDS</h4></li></ol>
<ol class="alpha"><li>first</li><li>second</li><li>third</li><li>fourth</li></ol>
<ol class="roman"><li>x</li><li>y</li></ol>
<script>var secret = 1;</script>
</section></body></html>"""


def test_annotate_markers():
    from rtq.snapshot import ANNOTATE_JS

    with pw.sync_playwright() as p:
        try:
            browser = p.chromium.launch()
        except Exception as e:  # browser binary not installed
            pytest.skip(f"chromium unavailable: {e}")
        page = browser.new_page()
        # Serve the fixture on an https origin (a secure context, like the real page) without network.
        page.route("https://fixture.test/**", lambda r: r.fulfill(body=HTML, content_type="text/html"))
        page.goto("https://fixture.test/")
        out = page.evaluate(ANNOTATE_JS.read_text())
        browser.close()
    html = out["annotated_html"]
    assert 'data-m="3"' in html
    assert 'data-m="d"' in html  # fourth lower-alpha item
    assert 'data-m="ii"' in html
    assert "<script" not in html
    assert len(out["annotated_html_sha256"]) == 64
