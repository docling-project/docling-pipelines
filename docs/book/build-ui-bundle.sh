#!/usr/bin/env bash
# =============================================================================
# build-ui-bundle.sh — Assemble the custom Antora UI bundle (ui-bundle.zip)
#
# The bundle is a ZIP file with the directory structure Antora expects:
#   css/           stylesheets
#   js/            scripts
#   helpers/       Handlebars helpers
#   layouts/       Handlebars page layouts
#   partials/      Handlebars partials (header, footer, nav, breadcrumbs…)
#   img/           images / icons
#   font/          web fonts (none bundled — using system + Google Fonts CDN)
# =============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SRC="$SCRIPT_DIR/ui-src"
BUNDLE="$SCRIPT_DIR/ui/ui-bundle.zip"

mkdir -p "$SCRIPT_DIR/ui"

if ! command -v zip &>/dev/null; then
  echo "ERROR: 'zip' is required. Install with: brew install zip  OR  apt install zip" >&2
  exit 1
fi

# Remove old bundle
rm -f "$BUNDLE"

echo "Assembling UI source at $SRC"

# ─── CSS ──────────────────────────────────────────────────────────────────────
mkdir -p "$SRC/css"
cat > "$SRC/css/site.css" << 'ENDCSS'
/* ============================================================
   Docling-pipelines Documentation — Custom Antora UI Theme
   Inspired by IBM technical book aesthetic (dark navy + cyan)
   ============================================================ */

/* ── Fonts ── */
@import url('https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;600&family=IBM+Plex+Sans:ital,wght@0,300;0,400;0,600;0,700;1,400&display=swap');

/* ── CSS Variables ── */
:root {
  --color-bg:          #0f1117;
  --color-bg-alt:      #161b27;
  --color-bg-card:     #1a2035;
  --color-surface:     #1e2740;
  --color-border:      #2a3550;
  --color-accent:      #33b1ff;
  --color-accent-dim:  #1a6ea0;
  --color-accent-glow: rgba(51,177,255,.15);
  --color-text:        #d4dbe8;
  --color-text-dim:    #8898aa;
  --color-text-head:   #ffffff;
  --color-code-bg:     #111827;
  --color-code-text:   #e2e8f0;
  --color-warn:        #f59e0b;
  --color-note:        #33b1ff;
  --color-tip:         #34d399;
  --color-caution:     #f87171;
  --nav-width:         280px;
  --header-height:     60px;
  --font-body:         'IBM Plex Sans', system-ui, sans-serif;
  --font-mono:         'IBM Plex Mono', 'Courier New', monospace;
  --radius:            6px;
  --shadow:            0 4px 24px rgba(0,0,0,.45);
}

/* ── Reset / Base ── */
*, *::before, *::after { box-sizing: border-box; margin: 0; padding: 0; }

html { font-size: 16px; scroll-behavior: smooth; }

body {
  background: var(--color-bg);
  color: var(--color-text);
  font-family: var(--font-body);
  font-weight: 400;
  line-height: 1.7;
  -webkit-font-smoothing: antialiased;
}

/* ── Layout shell ── */
.site-wrapper {
  display: flex;
  flex-direction: column;
  min-height: 100vh;
}

.site-body {
  display: flex;
  flex: 1;
  padding-top: var(--header-height);
}

/* ── Top header ── */
.site-header {
  position: fixed;
  top: 0; left: 0; right: 0;
  height: var(--header-height);
  background: var(--color-bg-alt);
  border-bottom: 1px solid var(--color-border);
  display: flex;
  align-items: center;
  padding: 0 24px;
  z-index: 200;
  gap: 16px;
}

.site-header .logo {
  display: flex;
  align-items: center;
  gap: 10px;
  text-decoration: none;
}

.site-header .logo-img { width: 40px; height: 40px; object-fit: contain; flex-shrink: 0; }

.site-header .logo-mark {
  width: 32px; height: 32px;
  background: var(--color-accent);
  border-radius: 6px;
  display: flex; align-items: center; justify-content: center;
  font-weight: 700;
  font-size: 14px;
  color: var(--color-bg);
  letter-spacing: -.5px;
  flex-shrink: 0;
}

.site-header .logo-text {
  font-size: 17px;
  font-weight: 700;
  color: var(--color-text-head);
  letter-spacing: -.3px;
}

.site-header .logo-subtitle {
  font-size: 11px;
  color: var(--color-text-dim);
  font-weight: 400;
  letter-spacing: .5px;
  text-transform: uppercase;
}

.site-header .header-right {
  margin-left: auto;
  display: flex;
  align-items: center;
  gap: 12px;
}

.site-header .version-badge {
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  color: var(--color-accent);
  font-family: var(--font-mono);
  font-size: 11px;
  padding: 3px 10px;
  border-radius: 20px;
  letter-spacing: .5px;
}

/* ── Sidebar navigation ── */
.nav-sidebar {
  width: var(--nav-width);
  flex-shrink: 0;
  background: var(--color-bg-alt);
  border-right: 1px solid var(--color-border);
  overflow-y: auto;
  height: calc(100vh - var(--header-height));
  position: sticky;
  top: var(--header-height);
  padding: 24px 0 40px;
}

.nav-sidebar::-webkit-scrollbar { width: 5px; }
.nav-sidebar::-webkit-scrollbar-track { background: transparent; }
.nav-sidebar::-webkit-scrollbar-thumb { background: var(--color-border); border-radius: 3px; }

.nav-list { list-style: none; }

.nav-list .nav-item > .nav-link {
  display: block;
  padding: 7px 24px;
  color: var(--color-text-dim);
  font-size: 13px;
  font-weight: 500;
  text-decoration: none;
  letter-spacing: .1px;
  transition: color .15s, background .15s;
  border-left: 3px solid transparent;
}

.nav-list .nav-item > .nav-link:hover {
  color: var(--color-text);
  background: var(--color-bg-card);
}

.nav-list .nav-item.is-current-page > .nav-link,
.nav-list .nav-item.is-current-page > .nav-link:hover {
  color: var(--color-accent);
  border-left-color: var(--color-accent);
  background: var(--color-accent-glow);
  font-weight: 600;
}

/* nested nav items */
.nav-list .nav-list .nav-item > .nav-link {
  padding-left: 40px;
  font-size: 12.5px;
}

.nav-title {
  display: block;
  padding: 6px 24px 4px;
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 1.2px;
  text-transform: uppercase;
  color: var(--color-text-dim);
  margin-top: 16px;
}

/* ── Main content area ── */
.main-content {
  flex: 1;
  min-width: 0;
  padding: 48px 64px;
  max-width: 880px;
}

/* ── Article / page content ── */
.doc {
  max-width: 780px;
}

/* ── Headings ── */
h1, h2, h3, h4, h5, h6 {
  color: var(--color-text-head);
  font-weight: 700;
  line-height: 1.25;
  margin: 2em 0 .6em;
}

h1 { font-size: 2.2rem; margin-top: 0; border-bottom: 1px solid var(--color-border); padding-bottom: .5em; }
h2 { font-size: 1.6rem; border-bottom: 1px solid var(--color-border); padding-bottom: .3em; }
h3 { font-size: 1.2rem; }
h4 { font-size: 1rem; }

/* Chapter number decoration */
.sect1 > h2::before {
  content: attr(data-sectnum);
  display: none;
}

/* ── Paragraph ── */
p { margin: 0 0 1em; }

/* ── Links ── */
a { color: var(--color-accent); text-decoration: none; }
a:hover { text-decoration: underline; }

/* ── Code blocks ── */
pre {
  background: var(--color-code-bg);
  border: 1px solid var(--color-border);
  border-radius: var(--radius);
  padding: 20px 24px;
  overflow-x: auto;
  margin: 1.25em 0;
  position: relative;
}

pre code {
  font-family: var(--font-mono);
  font-size: .875rem;
  color: var(--color-code-text);
  background: none;
  padding: 0;
  border: none;
}

code {
  font-family: var(--font-mono);
  font-size: .875em;
  background: var(--color-code-bg);
  color: var(--color-accent);
  padding: 2px 6px;
  border-radius: 4px;
  border: 1px solid var(--color-border);
}

/* Syntax highlight colours (highlight.js dark) */
.hljs-keyword, .hljs-selector-tag  { color: #c678dd; }
.hljs-string, .hljs-attr           { color: #98c379; }
.hljs-number                       { color: #d19a66; }
.hljs-comment                      { color: #5c6370; font-style: italic; }
.hljs-variable, .hljs-template-variable { color: #e06c75; }
.hljs-built_in, .hljs-type         { color: #61afef; }
.hljs-literal                      { color: #56b6c2; }
.hljs-title.function_              { color: #61afef; }
.hljs-meta                         { color: #f59e0b; }

/* ── Admonition blocks ── */
.admonitionblock {
  border-radius: var(--radius);
  padding: 16px 20px;
  margin: 1.5em 0;
  display: flex;
  gap: 16px;
  border-left: 4px solid;
}

.admonitionblock td.icon { flex-shrink: 0; min-width: 24px; }
.admonitionblock td.icon .title {
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 1px;
  text-transform: uppercase;
}

.admonitionblock td.content { flex: 1; }
.admonitionblock td.content p { margin: 0; font-size: .9rem; }

.admonitionblock.note   { background: rgba(51,177,255,.08); border-color: var(--color-note); }
.admonitionblock.tip    { background: rgba(52,211,153,.08); border-color: var(--color-tip); }
.admonitionblock.caution{ background: rgba(248,113,113,.08); border-color: var(--color-caution); }
.admonitionblock.warning{ background: rgba(245,158,11,.08);  border-color: var(--color-warn); }
.admonitionblock.important { background: rgba(196,141,255,.08); border-color: #c48dff; }

.admonitionblock.note    .title { color: var(--color-note); }
.admonitionblock.tip     .title { color: var(--color-tip); }
.admonitionblock.caution .title { color: var(--color-caution); }
.admonitionblock.warning .title { color: var(--color-warn); }
.admonitionblock.important .title { color: #c48dff; }

/* ── Tables ── */
table.tableblock {
  width: 100%;
  border-collapse: collapse;
  margin: 1.5em 0;
  font-size: .9rem;
}

table.tableblock th {
  background: var(--color-surface);
  color: var(--color-text-head);
  font-weight: 600;
  padding: 10px 16px;
  text-align: left;
  border: 1px solid var(--color-border);
  letter-spacing: .3px;
  font-size: .8rem;
  text-transform: uppercase;
}

table.tableblock td {
  padding: 9px 16px;
  border: 1px solid var(--color-border);
  vertical-align: top;
}

table.tableblock tr:nth-child(even) td {
  background: var(--color-bg-card);
}

table.tableblock tr:hover td {
  background: var(--color-surface);
}

/* ── Lists ── */
ul, ol { padding-left: 1.5em; margin: 0 0 1em; }
li { margin: .3em 0; }

/* ── Definition lists ── */
dl dt { font-weight: 600; color: var(--color-text-head); margin-top: .75em; }
dl dd { margin-left: 1.5em; color: var(--color-text-dim); }

/* ── Horizontal rule ── */
hr { border: none; border-top: 1px solid var(--color-border); margin: 2em 0; }

/* ── Breadcrumbs ── */
.breadcrumbs {
  font-size: 12px;
  color: var(--color-text-dim);
  margin-bottom: 28px;
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.breadcrumbs a { color: var(--color-text-dim); }
.breadcrumbs a:hover { color: var(--color-accent); }
.breadcrumbs .separator { color: var(--color-border); }
.breadcrumbs .current { color: var(--color-text); }

/* ── Page navigation (prev / next) ── */
.page-nav {
  display: flex;
  justify-content: space-between;
  gap: 16px;
  margin-top: 64px;
  padding-top: 24px;
  border-top: 1px solid var(--color-border);
}

.page-nav a {
  display: flex;
  flex-direction: column;
  padding: 16px 20px;
  background: var(--color-bg-card);
  border: 1px solid var(--color-border);
  border-radius: var(--radius);
  text-decoration: none;
  min-width: 0;
  flex: 1;
  max-width: 48%;
  transition: border-color .15s, background .15s;
}

.page-nav a:hover {
  border-color: var(--color-accent);
  background: var(--color-accent-glow);
}

.page-nav .nav-dir {
  font-size: 11px;
  color: var(--color-text-dim);
  text-transform: uppercase;
  letter-spacing: .8px;
  font-weight: 600;
  margin-bottom: 4px;
}

.page-nav .nav-title {
  font-size: 14px;
  color: var(--color-text-head);
  font-weight: 500;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.page-nav .next { text-align: right; margin-left: auto; }

/* ── Footer ── */
.site-footer {
  background: var(--color-bg-alt);
  border-top: 1px solid var(--color-border);
  padding: 16px 24px;
  font-size: 12px;
  color: var(--color-text-dim);
  display: flex;
  align-items: center;
  gap: 16px;
}

.site-footer a { color: var(--color-text-dim); }
.site-footer a:hover { color: var(--color-accent); }

/* ── TOC (right sidebar) ── */
.toc-nav {
  width: 220px;
  flex-shrink: 0;
  position: sticky;
  top: calc(var(--header-height) + 48px);
  align-self: flex-start;
  max-height: calc(100vh - var(--header-height) - 80px);
  overflow-y: auto;
  padding: 0 16px;
  font-size: 12px;
}

.toc-nav::-webkit-scrollbar { width: 3px; }
.toc-nav::-webkit-scrollbar-thumb { background: var(--color-border); }

.toc-nav .toc-title {
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 1.2px;
  text-transform: uppercase;
  color: var(--color-text-dim);
  margin-bottom: 12px;
}

.toc-nav a {
  display: block;
  color: var(--color-text-dim);
  padding: 4px 0 4px 8px;
  border-left: 2px solid transparent;
  line-height: 1.4;
  transition: color .15s;
}

.toc-nav a.toc-h2 {
  font-weight: 600;
  color: var(--color-text);
  margin-top: 6px;
  margin-bottom: 2px;
}

.toc-nav a.toc-h3 {
  padding-left: 16px;
  font-size: 11.5px;
}

.toc-nav a.toc-h4 {
  padding-left: 24px;
  font-size: 11px;
}

.toc-nav a:hover, .toc-nav a.is-active {
  color: var(--color-accent);
  border-left-color: var(--color-accent);
}

/* ── Hero (index page) ── */
.hero {
  background: linear-gradient(135deg, var(--color-bg-alt) 0%, var(--color-bg-card) 100%);
  border: 1px solid var(--color-border);
  border-radius: 12px;
  padding: 48px 48px;
  margin-bottom: 48px;
  position: relative;
  overflow: hidden;
}

.hero::before {
  content: '';
  position: absolute;
  top: -40px; right: -40px;
  width: 300px; height: 300px;
  background: radial-gradient(circle, var(--color-accent-glow) 0%, transparent 70%);
  pointer-events: none;
}

.hero h1 {
  border: none;
  padding: 0;
  font-size: 2.6rem;
  background: linear-gradient(135deg, #ffffff 0%, var(--color-accent) 100%);
  -webkit-background-clip: text;
  -webkit-text-fill-color: transparent;
  background-clip: text;
  margin-bottom: .4em;
}

.hero .hero-sub {
  font-size: 1.1rem;
  color: var(--color-text-dim);
  max-width: 600px;
  line-height: 1.6;
}

/* ── Chip / badge ── */
.chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: 20px;
  padding: 4px 12px;
  font-size: 11px;
  font-weight: 600;
  color: var(--color-text-dim);
  letter-spacing: .4px;
  text-transform: uppercase;
  margin: 0 4px 8px 0;
}

.chip.accent { background: var(--color-accent-glow); border-color: var(--color-accent-dim); color: var(--color-accent); }

/* ── Responsive ── */
@media (max-width: 1280px) {
  .toc-nav { display: none; }
  .main-content { padding: 40px 48px; }
}

@media (max-width: 900px) {
  .nav-sidebar { display: none; }
  .main-content { padding: 32px 24px; }
}

@media (max-width: 600px) {
  h1 { font-size: 1.7rem; }
  h2 { font-size: 1.3rem; }
  .hero { padding: 32px 24px; }
  .hero h1 { font-size: 2rem; }
}
ENDCSS

# ─── JS ───────────────────────────────────────────────────────────────────────
mkdir -p "$SRC/js"
cat > "$SRC/js/site.js" << 'ENDJS'
/* Docling-pipelines Documentation — Site JS */

(function () {
  'use strict';

  // ── Highlight.js ───────────────────────────────────────────────────────────
  if (window.hljs) {
    hljs.configure({ ignoreUnescapedHTML: true });
    document.querySelectorAll('pre code').forEach(function (block) {
      hljs.highlightElement(block);
    });
  }

  // ── Build Table of Contents ───────────────────────────────────────────────
  (function () {
    var tocNav = document.querySelector('.toc-nav');
    if (!tocNav) return;

    var tocMenu = tocNav.querySelector('.toc-menu') || tocNav;
    var headings = document.querySelectorAll('.doc h2, .doc h3');
    var validHeadings = [];

    headings.forEach(function (h) {
      if (h.id && h.id !== '_chapters') {
        validHeadings.push(h);
      }
    });

    if (validHeadings.length <= 1) {
      tocNav.style.display = 'none';
      return;
    }

    tocNav.style.display = '';
    tocMenu.innerHTML = '';

    validHeadings.forEach(function (h) {
      var a = document.createElement('a');
      a.href = '#' + h.id;
      a.textContent = h.textContent.trim();
      var tag = h.tagName.toLowerCase();
      if (tag === 'h2') {
        a.classList.add('toc-h2');
      } else if (tag === 'h3') {
        a.classList.add('toc-h3');
      } else if (tag === 'h4') {
        a.classList.add('toc-h4');
      }
      tocMenu.appendChild(a);
    });

    // ── Active TOC link on scroll ────────────────────────────────────────────
    var tocLinks = tocNav.querySelectorAll('a');
    if (tocLinks.length && validHeadings.length) {
      var observer = new IntersectionObserver(function (entries) {
        entries.forEach(function (entry) {
          if (entry.isIntersecting) {
            var id = entry.target.id;
            tocLinks.forEach(function (a) {
              a.classList.toggle('is-active', a.getAttribute('href') === '#' + id);
            });
          }
        });
      }, { rootMargin: '-60px 0px -70% 0px' });

      validHeadings.forEach(function (h) { observer.observe(h); });
    }
  }());

  // ── Keyboard shortcut: / focuses search (future) ──────────────────────────
  document.addEventListener('keydown', function (e) {
    if (e.key === '/' && document.activeElement.tagName !== 'INPUT') {
      e.preventDefault();
      var searchInput = document.getElementById('search-input');
      if (searchInput) searchInput.focus();
    }
  });

  // ── Copy button on code blocks ─────────────────────────────────────────────
  document.querySelectorAll('pre').forEach(function (pre) {
    var btn = document.createElement('button');
    btn.className = 'copy-btn';
    btn.title = 'Copy to clipboard';
    btn.innerHTML = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 01-2-2V4a2 2 0 012-2h9a2 2 0 012 2v1"/></svg>';
    pre.style.position = 'relative';
    pre.appendChild(btn);

    btn.addEventListener('click', function () {
      var code = pre.querySelector('code');
      if (code) {
        navigator.clipboard.writeText(code.innerText).then(function () {
          btn.innerHTML = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="20 6 9 17 4 12"/></svg>';
          setTimeout(function () {
            btn.innerHTML = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 01-2-2V4a2 2 0 012-2h9a2 2 0 012 2v1"/></svg>';
          }, 1800);
        });
      }
    });
  });
})();
ENDJS

# copy-btn CSS patch appended to site.css
cat >> "$SRC/css/site.css" << 'ENDCSS'

/* ── Copy button (injected by JS) ── */
.copy-btn {
  position: absolute;
  top: 10px; right: 12px;
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: 4px;
  color: var(--color-text-dim);
  cursor: pointer;
  padding: 4px 6px;
  display: flex; align-items: center; justify-content: center;
  opacity: 1;
  transition: opacity .2s, color .15s;
}
pre:hover .copy-btn { opacity: 1; }
.copy-btn:hover { color: var(--color-accent); border-color: var(--color-accent-dim); }
ENDCSS

# ─── Handlebars helpers ───────────────────────────────────────────────────────
mkdir -p "$SRC/helpers"
cat > "$SRC/helpers/year.js" << 'ENDJS'
'use strict'
module.exports = () => new Date().getFullYear()
ENDJS

cat > "$SRC/helpers/eq.js" << 'ENDJS'
'use strict'
module.exports = function (a, b, options) {
  return a === b ? options.fn(this) : options.inverse(this)
}
ENDJS

cat > "$SRC/helpers/or.js" << 'ENDJS'
'use strict'
module.exports = function (...args) {
  const options = args.pop()
  return args.some(Boolean)
    ? (options && options.fn ? options.fn(this) : true)
    : (options && options.inverse ? options.inverse(this) : false)
}
ENDJS

cat > "$SRC/helpers/relativizeUrlPath.js" << 'ENDJS'
'use strict'

const path = require('node:path').posix

module.exports = function relativizeUrlPath (to, from) {
  if (!to) return '#'
  if (!from || typeof from !== 'string') return to
  if (to === from) return '#'

  const normalizedTo = to.startsWith('/') ? to : '/' + to
  const normalizedFrom = from.startsWith('/') ? from : '/' + from
  const fromDir = path.dirname(normalizedFrom)
  return path.relative(fromDir, normalizedTo) || '.'
}
ENDJS

# ─── Layouts ──────────────────────────────────────────────────────────────────
mkdir -p "$SRC/layouts"
cat > "$SRC/layouts/default.hbs" << 'ENDHBS'
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <meta name="generator" content="Antora {{antoraVersion}}">
  <title>{{#if page.title}}{{page.title}} :: {{/if}}{{site.title}}</title>
  <meta name="description" content="{{#if page.description}}{{page.description}}{{else}}Docling-pipelines documentation{{/if}}">
  <link rel="icon" type="image/png" href="{{uiRootPath}}/img/favicon.png">
  <style>
/* ============================================================
   Docling-pipelines Documentation — Custom Antora UI Theme
   Inspired by IBM technical book aesthetic (dark navy + cyan)
   ============================================================ */

/* ── Fonts ── */
@import url('https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;600&family=IBM+Plex+Sans:ital,wght@0,300;0,400;0,600;0,700;1,400&display=swap');

/* ── CSS Variables — dark mode (default) ── */
:root {
  --color-bg:          #0f1117;
  --color-bg-alt:      #161b27;
  --color-bg-card:     #1a2035;
  --color-surface:     #1e2740;
  --color-border:      #2a3550;
  --color-accent:      #33b1ff;
  --color-accent-dim:  #1a6ea0;
  --color-accent-glow: rgba(51,177,255,.15);
  --color-text:        #d4dbe8;
  --color-text-dim:    #8898aa;
  --color-text-head:   #ffffff;
  --color-code-bg:     #111827;
  --color-code-text:   #e2e8f0;
  --color-warn:        #f59e0b;
  --color-note:        #33b1ff;
  --color-tip:         #34d399;
  --color-caution:     #f87171;
  --nav-width:         280px;
  --header-height:     60px;
  --font-body:         'IBM Plex Sans', system-ui, sans-serif;
  --font-mono:         'IBM Plex Mono', 'Courier New', monospace;
  --radius:            6px;
  --shadow:            0 4px 24px rgba(0,0,0,.45);
}

/* ── CSS Variables — light mode ── */
html.light {
  --color-bg:          #f8f9fb;
  --color-bg-alt:      #ffffff;
  --color-bg-card:     #ffffff;
  --color-surface:     #eef1f6;
  --color-border:      #d0d7e3;
  --color-accent:      #0062cc;
  --color-accent-dim:  #aac8ee;
  --color-accent-glow: rgba(0,98,204,.10);
  --color-text:        #1f2328;
  --color-text-dim:    #57606a;
  --color-text-head:   #0d1117;
  --color-code-bg:     #f0f2f5;
  --color-code-text:   #1f2328;
  --color-warn:        #b45309;
  --color-note:        #0062cc;
  --color-tip:         #1a7f4b;
  --color-caution:     #cf222e;
  --shadow:            0 4px 16px rgba(0,0,0,.10);
}

/* ── Reset / Base ── */
*, *::before, *::after { box-sizing: border-box; margin: 0; padding: 0; }

html { font-size: 16px; scroll-behavior: smooth; }

body {
  background: var(--color-bg);
  color: var(--color-text);
  font-family: var(--font-body);
  font-weight: 400;
  line-height: 1.7;
  -webkit-font-smoothing: antialiased;
}

/* ── Layout shell ── */
.site-wrapper {
  display: flex;
  flex-direction: column;
  min-height: 100vh;
}

.site-body {
  display: flex;
  flex: 1;
  padding-top: var(--header-height);
}

/* ── Top header ── */
.site-header {
  position: fixed;
  top: 0; left: 0; right: 0;
  height: var(--header-height);
  background: var(--color-bg-alt);
  border-bottom: 1px solid var(--color-border);
  display: flex;
  align-items: center;
  padding: 0 24px;
  z-index: 200;
  gap: 16px;
}

.site-header .logo {
  display: flex;
  align-items: center;
  gap: 10px;
  text-decoration: none;
}

.site-header .logo-img { width: 40px; height: 40px; object-fit: contain; flex-shrink: 0; }

.site-header .logo-mark {
  width: 32px; height: 32px;
  background: var(--color-accent);
  border-radius: 6px;
  display: flex; align-items: center; justify-content: center;
  font-weight: 700;
  font-size: 14px;
  color: var(--color-bg);
  letter-spacing: -.5px;
  flex-shrink: 0;
}

.site-header .logo-text {
  font-size: 17px;
  font-weight: 700;
  color: var(--color-text-head);
  letter-spacing: -.3px;
}

.site-header .logo-subtitle {
  font-size: 11px;
  color: var(--color-text-dim);
  font-weight: 400;
  letter-spacing: .5px;
  text-transform: uppercase;
}

.site-header .header-right {
  margin-left: auto;
  display: flex;
  align-items: center;
  gap: 12px;
}

.site-header .version-badge {
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  color: var(--color-accent);
  font-family: var(--font-mono);
  font-size: 11px;
  padding: 3px 10px;
  border-radius: 20px;
  letter-spacing: .5px;
}

/* ── Sidebar navigation ── */
.nav-sidebar {
  width: var(--nav-width);
  flex-shrink: 0;
  background: var(--color-bg-alt);
  border-right: 1px solid var(--color-border);
  overflow-y: auto;
  height: calc(100vh - var(--header-height));
  position: sticky;
  top: var(--header-height);
  padding: 24px 0 40px;
}

.nav-sidebar::-webkit-scrollbar { width: 5px; }
.nav-sidebar::-webkit-scrollbar-track { background: transparent; }
.nav-sidebar::-webkit-scrollbar-thumb { background: var(--color-border); border-radius: 3px; }

.nav-list { list-style: none; }

.nav-list .nav-item > .nav-link {
  display: block;
  padding: 7px 24px;
  color: var(--color-text-dim);
  font-size: 13px;
  font-weight: 500;
  text-decoration: none;
  letter-spacing: .1px;
  transition: color .15s, background .15s;
  border-left: 3px solid transparent;
}

.nav-list .nav-item > .nav-link:hover {
  color: var(--color-text);
  background: var(--color-bg-card);
}

.nav-list .nav-item.is-current-page > .nav-link,
.nav-list .nav-item.is-current-page > .nav-link:hover {
  color: var(--color-accent);
  border-left-color: var(--color-accent);
  background: var(--color-accent-glow);
  font-weight: 600;
}

/* nested nav items */
.nav-list .nav-list .nav-item > .nav-link {
  padding-left: 40px;
  font-size: 12.5px;
}

.nav-title {
  display: block;
  padding: 6px 24px 4px;
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 1.2px;
  text-transform: uppercase;
  color: var(--color-text-dim);
  margin-top: 16px;
}

/* ── Main content area ── */
.main-content {
  flex: 1;
  min-width: 0;
  padding: 48px 64px;
  max-width: 880px;
}

/* ── Article / page content ── */
.doc {
  max-width: 780px;
}

/* ── Headings ── */
h1, h2, h3, h4, h5, h6 {
  color: var(--color-text-head);
  font-weight: 700;
  line-height: 1.25;
  margin: 2em 0 .6em;
}

h1 { font-size: 2.2rem; margin-top: 0; border-bottom: 1px solid var(--color-border); padding-bottom: .5em; }
h2 { font-size: 1.6rem; border-bottom: 1px solid var(--color-border); padding-bottom: .3em; }
h3 { font-size: 1.2rem; }
h4 { font-size: 1rem; }

/* Chapter number decoration */
.sect1 > h2::before {
  content: attr(data-sectnum);
  display: none;
}

/* ── Paragraph ── */
p { margin: 0 0 1em; }

/* ── Links ── */
a { color: var(--color-accent); text-decoration: none; }
a:hover { text-decoration: underline; }

/* ── Code blocks ── */
pre {
  background: var(--color-code-bg);
  border: 1px solid var(--color-border);
  border-radius: var(--radius);
  padding: 20px 24px;
  overflow-x: auto;
  margin: 1.25em 0;
  position: relative;
}

pre code {
  font-family: var(--font-mono);
  font-size: .875rem;
  color: var(--color-code-text);
  background: none;
  padding: 0;
  border: none;
}

code {
  font-family: var(--font-mono);
  font-size: .875em;
  background: var(--color-code-bg);
  color: var(--color-accent);
  padding: 2px 6px;
  border-radius: 4px;
  border: 1px solid var(--color-border);
}

/* Syntax highlight colours (highlight.js dark) */
.hljs-keyword, .hljs-selector-tag  { color: #c678dd; }
.hljs-string, .hljs-attr           { color: #98c379; }
.hljs-number                       { color: #d19a66; }
.hljs-comment                      { color: #5c6370; font-style: italic; }
.hljs-variable, .hljs-template-variable { color: #e06c75; }
.hljs-built_in, .hljs-type         { color: #61afef; }
.hljs-literal                      { color: #56b6c2; }
.hljs-title.function_              { color: #61afef; }
.hljs-meta                         { color: #f59e0b; }

/* ── Admonition blocks ── */
.admonitionblock {
  border-radius: var(--radius);
  padding: 16px 20px;
  margin: 1.5em 0;
  display: flex;
  gap: 16px;
  border-left: 4px solid;
}

.admonitionblock td.icon { flex-shrink: 0; min-width: 24px; }
.admonitionblock td.icon .title {
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 1px;
  text-transform: uppercase;
}

.admonitionblock td.content { flex: 1; }
.admonitionblock td.content p { margin: 0; font-size: .9rem; }

.admonitionblock.note   { background: rgba(51,177,255,.08); border-color: var(--color-note); }
.admonitionblock.tip    { background: rgba(52,211,153,.08); border-color: var(--color-tip); }
.admonitionblock.caution{ background: rgba(248,113,113,.08); border-color: var(--color-caution); }
.admonitionblock.warning{ background: rgba(245,158,11,.08);  border-color: var(--color-warn); }
.admonitionblock.important { background: rgba(196,141,255,.08); border-color: #c48dff; }

.admonitionblock.note    .title { color: var(--color-note); }
.admonitionblock.tip     .title { color: var(--color-tip); }
.admonitionblock.caution .title { color: var(--color-caution); }
.admonitionblock.warning .title { color: var(--color-warn); }
.admonitionblock.important .title { color: #c48dff; }

/* ── Tables ── */
table.tableblock {
  width: 100%;
  border-collapse: collapse;
  margin: 1.5em 0;
  font-size: .9rem;
}

table.tableblock th {
  background: var(--color-surface);
  color: var(--color-text-head);
  font-weight: 600;
  padding: 10px 16px;
  text-align: left;
  border: 1px solid var(--color-border);
  letter-spacing: .3px;
  font-size: .8rem;
  text-transform: uppercase;
}

table.tableblock td {
  padding: 9px 16px;
  border: 1px solid var(--color-border);
  vertical-align: top;
}

table.tableblock tr:nth-child(even) td {
  background: var(--color-bg-card);
}

table.tableblock tr:hover td {
  background: var(--color-surface);
}

/* ── Lists ── */
ul, ol { padding-left: 1.5em; margin: 0 0 1em; }
li { margin: .3em 0; }

/* ── Definition lists ── */
dl dt { font-weight: 600; color: var(--color-text-head); margin-top: .75em; }
dl dd { margin-left: 1.5em; color: var(--color-text-dim); }

/* ── Horizontal rule ── */
hr { border: none; border-top: 1px solid var(--color-border); margin: 2em 0; }

/* ── Breadcrumbs ── */
.breadcrumbs {
  font-size: 12px;
  color: var(--color-text-dim);
  margin-bottom: 28px;
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.breadcrumbs a { color: var(--color-text-dim); }
.breadcrumbs a:hover { color: var(--color-accent); }
.breadcrumbs .separator { color: var(--color-border); }
.breadcrumbs .current { color: var(--color-text); }

/* ── Page navigation (prev / next) ── */
.page-nav {
  display: flex;
  justify-content: space-between;
  gap: 16px;
  margin-top: 64px;
  padding-top: 24px;
  border-top: 1px solid var(--color-border);
}

.page-nav a {
  display: flex;
  flex-direction: column;
  padding: 16px 20px;
  background: var(--color-bg-card);
  border: 1px solid var(--color-border);
  border-radius: var(--radius);
  text-decoration: none;
  min-width: 0;
  flex: 1;
  max-width: 48%;
  transition: border-color .15s, background .15s;
}

.page-nav a:hover {
  border-color: var(--color-accent);
  background: var(--color-accent-glow);
}

.page-nav .nav-dir {
  font-size: 11px;
  color: var(--color-text-dim);
  text-transform: uppercase;
  letter-spacing: .8px;
  font-weight: 600;
  margin-bottom: 4px;
}

.page-nav .nav-title {
  font-size: 14px;
  color: var(--color-text-head);
  font-weight: 500;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.page-nav .next { text-align: right; margin-left: auto; }

/* ── Footer ── */
.site-footer {
  background: var(--color-bg-alt);
  border-top: 1px solid var(--color-border);
  padding: 16px 24px;
  font-size: 12px;
  color: var(--color-text-dim);
  display: flex;
  align-items: center;
  gap: 16px;
}

.site-footer a { color: var(--color-text-dim); }
.site-footer a:hover { color: var(--color-accent); }

/* ── TOC (right sidebar) ── */
.toc-nav {
  width: 220px;
  flex-shrink: 0;
  position: sticky;
  top: calc(var(--header-height) + 48px);
  align-self: flex-start;
  max-height: calc(100vh - var(--header-height) - 80px);
  overflow-y: auto;
  padding: 0 16px;
  font-size: 12px;
}

.toc-nav::-webkit-scrollbar { width: 3px; }
.toc-nav::-webkit-scrollbar-thumb { background: var(--color-border); }

.toc-nav .toc-title {
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 1.2px;
  text-transform: uppercase;
  color: var(--color-text-dim);
  margin-bottom: 12px;
}

.toc-nav a {
  display: block;
  color: var(--color-text-dim);
  padding: 4px 0 4px 8px;
  border-left: 2px solid transparent;
  line-height: 1.4;
  transition: color .15s;
}

.toc-nav a.toc-h2 {
  font-weight: 600;
  color: var(--color-text);
  margin-top: 6px;
  margin-bottom: 2px;
}

.toc-nav a.toc-h3 {
  padding-left: 16px;
  font-size: 11.5px;
}

.toc-nav a.toc-h4 {
  padding-left: 24px;
  font-size: 11px;
}

.toc-nav a:hover, .toc-nav a.is-active {
  color: var(--color-accent);
  border-left-color: var(--color-accent);
}

/* ── Hero (index page) ── */
.hero {
  background: linear-gradient(135deg, var(--color-bg-alt) 0%, var(--color-bg-card) 100%);
  border: 1px solid var(--color-border);
  border-radius: 12px;
  padding: 48px 48px;
  margin-bottom: 48px;
  position: relative;
  overflow: hidden;
}

.hero::before {
  content: '';
  position: absolute;
  top: -40px; right: -40px;
  width: 300px; height: 300px;
  background: radial-gradient(circle, var(--color-accent-glow) 0%, transparent 70%);
  pointer-events: none;
}

.hero h1 {
  border: none;
  padding: 0;
  font-size: 2.6rem;
  background: linear-gradient(135deg, #ffffff 0%, var(--color-accent) 100%);
  -webkit-background-clip: text;
  -webkit-text-fill-color: transparent;
  background-clip: text;
  margin-bottom: .4em;
}

.hero .hero-sub {
  font-size: 1.1rem;
  color: var(--color-text-dim);
  max-width: 600px;
  line-height: 1.6;
}

/* ── Chip / badge ── */
.chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: 20px;
  padding: 4px 12px;
  font-size: 11px;
  font-weight: 600;
  color: var(--color-text-dim);
  letter-spacing: .4px;
  text-transform: uppercase;
  margin: 0 4px 8px 0;
}

.chip.accent { background: var(--color-accent-glow); border-color: var(--color-accent-dim); color: var(--color-accent); }

/* ── Responsive ── */
@media (max-width: 1280px) {
  .toc-nav { display: none; }
  .main-content { padding: 40px 48px; }
}

@media (max-width: 900px) {
  .nav-sidebar { display: none; }
  .main-content { padding: 32px 24px; }
}

@media (max-width: 600px) {
  h1 { font-size: 1.7rem; }
  h2 { font-size: 1.3rem; }
  .hero { padding: 32px 24px; }
  .hero h1 { font-size: 2rem; }
}

/* ── Copy button (injected by JS) ── */
.copy-btn {
  position: absolute;
  top: 10px; right: 12px;
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: 4px;
  color: var(--color-text-dim);
  cursor: pointer;
  padding: 4px 6px;
  display: flex; align-items: center; justify-content: center;
  opacity: 1;
  transition: opacity .2s, color .15s;
}
pre:hover .copy-btn { opacity: 1; }
.copy-btn:hover { color: var(--color-accent); border-color: var(--color-accent-dim); }

/* ── Theme toggle button ── */
.theme-toggle {
  background: none;
  border: 1px solid var(--color-border);
  color: var(--color-text-dim);
  border-radius: var(--radius);
  width: 34px; height: 34px;
  cursor: pointer;
  display: flex; align-items: center; justify-content: center;
  margin-left: 12px;
  transition: color .2s, border-color .2s;
  flex-shrink: 0;
}
.theme-toggle:hover { color: var(--color-accent); border-color: var(--color-accent-dim); }
.theme-toggle .icon-sun  { display: none; }
.theme-toggle .icon-moon { display: block; }
html.light .theme-toggle .icon-sun  { display: block; }
html.light .theme-toggle .icon-moon { display: none; }

/* ── Light mode: override highlight.js dark theme ── */
html.light pre code.hljs,
html.light pre code[class*="language-"] {
  background: var(--color-code-bg);
  color: var(--color-code-text);
}
html.light .hljs-keyword, html.light .hljs-selector-tag  { color: #7c3aed; }
html.light .hljs-string,  html.light .hljs-attr          { color: #166534; }
html.light .hljs-number                                   { color: #9a3412; }
html.light .hljs-comment                                  { color: #6b7280; font-style: italic; }
html.light .hljs-variable, html.light .hljs-template-variable { color: #b91c1c; }
html.light .hljs-built_in, html.light .hljs-type         { color: #1d4ed8; }
html.light .hljs-literal                                  { color: #0891b2; }
html.light .hljs-meta                                     { color: #b45309; }

  </style>
  <link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/highlight.js/11.9.0/styles/atom-one-dark.min.css">
  <script src="https://cdnjs.cloudflare.com/ajax/libs/highlight.js/11.9.0/highlight.min.js" defer></script>
  <script>
/* Docling-pipelines Documentation — Site JS */

(function () {
  'use strict';

  // ── Theme: restore saved preference before first paint (runs immediately) ──
  var saved = localStorage.getItem('dp-theme');
  if (saved === 'light') document.documentElement.classList.add('light');

  // ── Everything else needs the DOM to exist ─────────────────────────────────
  document.addEventListener('DOMContentLoaded', function () {

    // ── Highlight.js ──────────────────────────────────────────────────────────
    if (window.hljs) {
      hljs.configure({ ignoreUnescapedHTML: true });
      document.querySelectorAll('pre code').forEach(function (block) {
        hljs.highlightElement(block);
      });
    }

    // ── Active TOC link on scroll ─────────────────────────────────────────────
    // (Generated after chapter section numbering fix)

    // ── Keyboard shortcut: / focuses search (future) ──────────────────────────
    document.addEventListener('keydown', function (e) {
      if (e.key === '/' && document.activeElement.tagName !== 'INPUT') {
        e.preventDefault();
        var searchInput = document.getElementById('search-input');
        if (searchInput) searchInput.focus();
      }
    });

    // ── Theme toggle click ────────────────────────────────────────────────────
    var toggleBtn = document.getElementById('theme-toggle-btn');
    if (toggleBtn) {
      toggleBtn.addEventListener('click', function () {
        var isLight = document.documentElement.classList.toggle('light');
        localStorage.setItem('dp-theme', isLight ? 'light' : 'dark');
      });
    }

    // ── Copy button on code blocks ────────────────────────────────────────────
    document.querySelectorAll('pre').forEach(function (pre) {
      var btn = document.createElement('button');
      btn.className = 'copy-btn';
      btn.title = 'Copy to clipboard';
      btn.innerHTML = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 01-2-2V4a2 2 0 012-2h9a2 2 0 012 2v1"/></svg>';
      pre.style.position = 'relative';
      pre.appendChild(btn);

      btn.addEventListener('click', function () {
        var code = pre.querySelector('code');
        if (code) {
          navigator.clipboard.writeText(code.innerText).then(function () {
            btn.innerHTML = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="20 6 9 17 4 12"/></svg>';
            setTimeout(function () {
              btn.innerHTML = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 01-2-2V4a2 2 0 012-2h9a2 2 0 012 2v1"/></svg>';
            }, 1800);
          });
        }
      });
    });

    // ── Fix chapter section numbering ────────────────────────────────────────
    // sectnums always resets to 1 per page in Antora. Read the chapter number
    // from the filename (e.g. 05_extracting… → 5) and replace the leading "1."
    // on every heading text node with the correct chapter number.
    (function () {
      var m = window.location.pathname.match(/\/(\d{2})_[^/]+\.html$/);
      if (!m) return;
      var chap = parseInt(m[1], 10);
      if (chap === 1) return;
      document.querySelectorAll('.doc h2, .doc h3, .doc h4').forEach(function (h) {
        for (var i = 0; i < h.childNodes.length; i++) {
          var node = h.childNodes[i];
          if (node.nodeType === 3 && /^\d+\./.test(node.textContent)) {
            node.textContent = node.textContent.replace(/^\d+\./, chap + '.');
            break;
          }
        }
      });
    }());

    // ── Build Table of Contents ───────────────────────────────────────────────
    (function () {
      var tocNav = document.querySelector('.toc-nav');
      if (!tocNav) return;

      var tocMenu = tocNav.querySelector('.toc-menu') || tocNav;
      var headings = document.querySelectorAll('.doc h2, .doc h3');
      var validHeadings = [];

      headings.forEach(function (h) {
        if (h.id && h.id !== '_chapters') {
          validHeadings.push(h);
        }
      });

      if (validHeadings.length <= 1) {
        tocNav.style.display = 'none';
        return;
      }

      tocNav.style.display = '';
      tocMenu.innerHTML = '';

      validHeadings.forEach(function (h) {
        var a = document.createElement('a');
        a.href = '#' + h.id;
        a.textContent = h.textContent.trim();
        var tag = h.tagName.toLowerCase();
        if (tag === 'h2') {
          a.classList.add('toc-h2');
        } else if (tag === 'h3') {
          a.classList.add('toc-h3');
        } else if (tag === 'h4') {
          a.classList.add('toc-h4');
        }
        tocMenu.appendChild(a);
      });

      // ── Active TOC link on scroll ──────────────────────────────────────────
      var tocLinks = tocNav.querySelectorAll('a');
      if (tocLinks.length && validHeadings.length) {
        var observer = new IntersectionObserver(function (entries) {
          entries.forEach(function (entry) {
            if (entry.isIntersecting) {
              var id = entry.target.id;
              tocLinks.forEach(function (a) {
                a.classList.toggle('is-active', a.getAttribute('href') === '#' + id);
              });
            }
          });
        }, { rootMargin: '-60px 0px -70% 0px' });

        validHeadings.forEach(function (h) { observer.observe(h); });
      }
    }());

  }); // end DOMContentLoaded
})();

  </script>
</head>
<body>
  <div class="site-wrapper">
    {{> header}}
    <div class="site-body">
      {{> nav pageUrl=page.url}}
      <main class="main-content" id="main-content">
        {{> breadcrumbs pageUrl=page.url}}
        <article class="doc">
          {{{page.contents}}}
        </article>
        {{> pagination pageUrl=page.url}}
      </main>
      {{> toc}}
    </div>
    {{> footer}}
  </div>
</body>
</html>
ENDHBS

# ─── Partials ─────────────────────────────────────────────────────────────────
mkdir -p "$SRC/partials"

# Read version from antora.yml and bake it in as a literal
_ANTORA_VER=$(grep '^version:' "$SCRIPT_DIR/antora.yml" | sed "s/version://;s/[' \"]//g")

cat > "$SRC/partials/header.hbs" << ENDHBS
<header class="site-header">
  <a href="{{siteRootPath}}/index.html" class="logo">
    <img class="logo-img" src="{{uiRootPath}}/img/docling-pipeline.png" alt="Docling Pipelines logo">
    <div>
      <div class="logo-text">Docling-pipelines </div>
      <div class="logo-subtitle">The Definitive Guide</div>
    </div>
  </a>
  <div class="header-right">
    <span class="version-badge">v${_ANTORA_VER}</span>
    <button id="theme-toggle-btn" class="theme-toggle" title="Toggle light / dark mode" aria-label="Toggle theme">
      <svg class="icon-moon" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/></svg>
      <svg class="icon-sun"  width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="5"/><line x1="12" y1="1" x2="12" y2="3"/><line x1="12" y1="21" x2="12" y2="23"/><line x1="4.22" y1="4.22" x2="5.64" y2="5.64"/><line x1="18.36" y1="18.36" x2="19.78" y2="19.78"/><line x1="1" y1="12" x2="3" y2="12"/><line x1="21" y1="12" x2="23" y2="12"/><line x1="4.22" y1="19.78" x2="5.64" y2="18.36"/><line x1="18.36" y1="5.64" x2="19.78" y2="4.22"/></svg>
    </button>
  </div>
</header>
ENDHBS

cat > "$SRC/partials/nav.hbs" << 'ENDHBS'
<nav class="nav-sidebar" aria-label="Site navigation">
  {{#each site.components}}
  {{#each versions}}
  {{#each navigation}}
  <ul class="nav-list">
    {{> nav-item items=items currentPageUrl=@root.page.url}}
  </ul>
  {{/each}}
  {{/each}}
  {{/each}}
</nav>
ENDHBS

cat > "$SRC/partials/nav-item.hbs" << 'ENDHBS'
{{#each items}}
<li class="nav-item{{#if items}} is-expandable{{/if}}{{#if url}} {{#eq url ../currentPageUrl}}is-current-page{{/eq}}{{/if}}">
  {{#if url}}
  <a class="nav-link" href="{{relativizeUrlPath url ../currentPageUrl}}">{{content}}</a>
  {{else}}
  <span class="nav-title">{{content}}</span>
  {{/if}}
  {{#if items}}
  <ul class="nav-list">
    {{> nav-item items=items currentPageUrl=../currentPageUrl}}
  </ul>
  {{/if}}
</li>
{{/each}}
ENDHBS

cat > "$SRC/partials/breadcrumbs.hbs" << 'ENDHBS'
{{#if page.breadcrumbs.length}}
<nav class="breadcrumbs" aria-label="breadcrumbs">
  {{#each page.breadcrumbs}}
  {{#if url}}<a href="{{relativizeUrlPath url ../pageUrl}}">{{content}}</a>{{else}}<span class="current">{{content}}</span>{{/if}}
  {{#unless @last}}<span class="separator">›</span>{{/unless}}
  {{/each}}
</nav>
{{/if}}
ENDHBS

cat > "$SRC/partials/toc.hbs" << 'ENDHBS'
{{#if page.contents}}
<aside class="toc-nav" aria-label="Table of contents">
  <div class="toc-title">On this page</div>
  <div class="toc-menu"></div>
</aside>
{{/if}}
ENDHBS

cat > "$SRC/partials/pagination.hbs" << 'ENDHBS'
{{#if (or page.previous page.next)}}
<nav class="page-nav" aria-label="page navigation">
  {{#if page.previous}}
  <a href="{{relativizeUrlPath page.previous.url pageUrl}}" class="prev">
    <span class="nav-dir">← Previous</span>
    <span class="nav-title">{{page.previous.content}}</span>
  </a>
  {{/if}}
  {{#if page.next}}
  <a href="{{relativizeUrlPath page.next.url pageUrl}}" class="next">
    <span class="nav-dir">Next →</span>
    <span class="nav-title">{{page.next.content}}</span>
  </a>
  {{/if}}
</nav>
{{/if}}
ENDHBS

cat > "$SRC/partials/footer.hbs" << 'ENDHBS'
<footer class="site-footer">
  <span>Docling-pipelines Documentation</span>
  <span>·</span>
  <span>Built with <a href="https://antora.org" target="_blank" rel="noopener">Antora</a></span>
  <span>·</span>
  <span>© {{year}}</span>
</footer>
ENDHBS

# ─── img placeholder ─────────────────────────────────────────────────────────
mkdir -p "$SRC/img"
# Antora needs at least one file in img/
touch "$SRC/img/.keep"

# ─── logo + favicon (referenced by header.hbs and the layouts) ───────────────
cp "$SCRIPT_DIR/../assets/docling-pipeline.png" "$SRC/img/docling-pipeline.png"
cp "$SCRIPT_DIR/../assets/favicon.png" "$SRC/img/favicon.png"

# ─── ZIP it up ───────────────────────────────────────────────────────────────
echo "Creating $BUNDLE"
cd "$SRC"
zip -r "$BUNDLE" . -x "*.DS_Store"
cd "$SCRIPT_DIR"

echo "UI bundle ready: $BUNDLE"
