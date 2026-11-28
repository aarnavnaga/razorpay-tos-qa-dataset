// Runs inside the rendered razorpay.com/terms page (any Chromium).
// The page draws clause numbers with CSS counters (e.g. "3." then "a.", "b."), so the
// numbers are NOT in the HTML text. This script records the rendered marker of every
// <li> as data-m / data-style, strips scripts, styles and Framer class names, and
// returns the cleaned Terms section plus its SHA-256.
//
// The shipped snapshot was produced by running exactly this file (byte-identical; its
// sha256 is recorded in data/snapshot/capture_meta.json) in a desktop Chromium browser.
// The section is located by its heading text, not a Framer class name, because Framer
// class names change on redeploys.
async () => {
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  let node, hit = null;
  while ((node = walker.nextNode())) {
    if (node.textContent.includes('PAYMENTS: TERMS AND CONDITIONS')) { hit = node; break; }
  }
  if (!hit) throw new Error('Terms heading not found on page');
  const sec = hit.parentElement.closest('section');
  if (!sec) throw new Error('Terms <section> not found');

  function fmt(n, style) {
    style = (style || 'decimal').replace(/"/g, '');
    if (style.includes('lower-alpha') || style.includes('lower-latin')) return String.fromCharCode(96 + n);
    if (style.includes('upper-alpha') || style.includes('upper-latin')) return String.fromCharCode(64 + n);
    if (style.includes('lower-roman') || style.includes('upper-roman')) {
      const r = [[1000, 'm'], [900, 'cm'], [500, 'd'], [400, 'cd'], [100, 'c'], [90, 'xc'], [50, 'l'], [40, 'xl'], [10, 'x'], [9, 'ix'], [5, 'v'], [4, 'iv'], [1, 'i']];
      let s = '', m = n;
      for (const [v, c] of r) { while (m >= v) { s += c; m -= v; } }
      return style.includes('upper') ? s.toUpperCase() : s;
    }
    if (style.includes('disc') || style.includes('circle') || style.includes('square')) return '•';
    if (style === 'none' || style === '""') return '';
    return String(n);
  }

  const stats = {};
  sec.querySelectorAll('li').forEach((li) => {
    const p = li.parentElement;
    const sibs = [...p.children].filter((c) => c.tagName === 'LI');
    const idx = sibs.indexOf(li);
    const start = p.tagName === 'OL' ? parseInt(p.getAttribute('start') || '1') : 1;
    const before = getComputedStyle(li, '::before').content;
    let style = null;
    const m = before.match(/counter\(list-item(?:,\s*([a-z-]+))?\)/);
    if (m) {
      style = m[1] || getComputedStyle(p).listStyleType;
    } else {
      const lst = getComputedStyle(li).listStyleType;
      style = (lst && lst !== '""' && lst !== 'none') ? lst : getComputedStyle(p).listStyleType;
      if (before === 'none' && (lst === '""' || lst === 'none')) style = 'none';
    }
    const val = li.getAttribute('value') ? parseInt(li.getAttribute('value')) : start + idx;
    const marker = p.tagName === 'UL' ? '•' : fmt(val, style);
    li.setAttribute('data-m', marker);
    li.setAttribute('data-style', style);
    const key = p.tagName + ':' + style;
    stats[key] = (stats[key] || 0) + 1;
  });

  const c = sec.cloneNode(true);
  c.querySelectorAll('script,style,svg,img,noscript,button').forEach((x) => x.remove());
  c.querySelectorAll('*').forEach((x) => {
    for (const a of [...x.attributes]) {
      if (!['href', 'start', 'value', 'colspan', 'rowspan', 'data-m', 'data-style'].includes(a.name)) x.removeAttribute(a.name);
    }
  });
  const clean = c.outerHTML;
  // crypto.subtle exists only in secure (https) contexts; Python re-hashes regardless.
  let hex = null;
  if (globalThis.crypto && crypto.subtle) {
    const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(clean));
    hex = [...new Uint8Array(digest)].map((b) => b.toString(16).padStart(2, '0')).join('');
  }
  const banner = (document.body.innerText.match(/Effective [A-Z][a-z]+ \d{2}, \d{4}/) || [null])[0];
  return {
    url: location.href,
    fetched_at_utc: new Date().toISOString(),
    banner_effective: banner,
    list_marker_stats: stats,
    annotated_html_sha256: hex,
    annotated_html: clean,
  };
}
