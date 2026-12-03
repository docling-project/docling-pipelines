#!/usr/bin/env bash
# =============================================================================
# sync_docs.sh -- Sync docs/main with origin/main and rebuild affected docs
#
# Run from any directory while on the docs/main branch:
#
#   scripts/sync_docs.sh --check    # report what changed on main, change nothing
#   scripts/sync_docs.sh            # merge origin/main, regenerate HTML, rebuild
#                                   # the Antora book if it is affected, commit
#   scripts/sync_docs.sh --book     # also force an Antora book rebuild
#   scripts/sync_docs.sh --no-book  # never rebuild the Antora book
#
# The script never pushes. Review the result, then run:
#   git push origin docs/main
#
# What it does
#   1. Fetches origin and lists *.md files changed on origin/main since the last
#      sync (git diff HEAD...origin/main).
#   2. Splits them into: published (listed in docs/assets/md2html.py FILES),
#      unpublished (md files not in FILES -- add them if they should be), and
#      book-referenced (mentioned by a docs/book/chapters/*.adoc file).
#   3. Merges origin/main, runs md2html.py --all, and rebuilds the Antora book
#      (docs/book/site) when a book-referenced file changed or --book is given.
#   4. Commits the regenerated output with a sign-off (-s).
# =============================================================================
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

DOCS_BRANCH="docs/main"
UPSTREAM="origin/main"
MD2HTML="docs/assets/md2html.py"
CHAPTERS_DIR="docs/book/chapters"

CHECK_ONLY=false
BOOK_MODE="auto"   # auto | force | skip

for arg in "$@"; do
  case "$arg" in
    --check)   CHECK_ONLY=true ;;
    --book)    BOOK_MODE="force" ;;
    --no-book) BOOK_MODE="skip" ;;
    -h|--help) sed -n '2,26p' "${BASH_SOURCE[0]}"; exit 0 ;;
    *) echo "ERROR: unknown option: $arg" >&2; exit 2 ;;
  esac
done

# --- Preconditions -----------------------------------------------------------
current_branch="$(git rev-parse --abbrev-ref HEAD)"
case "$current_branch" in
  docs/*) ;;
  *) echo "ERROR: run this on $DOCS_BRANCH or a docs/* branch (current: $current_branch)." >&2
     exit 1 ;;
esac

if ! $CHECK_ONLY && [ -n "$(git status --porcelain)" ]; then
  echo "ERROR: working tree is not clean. Commit or stash first." >&2
  exit 1
fi

# --- Audit helpers (state of the working tree, independent of the diff) -------
# Markdown that is intentionally not published as an HTML page.
NOT_PUBLISHED_RE='^(\.github/|\.skills/|\.bob/|openspec/|tests/|frontend/|src/|docker/|examples/|sample_flows/|docs_mcp/|docs/book/)|^(AGENTS|CLAUDE|FRONTEND_BUILD_INTEGRATION)\.md$|^docs/README\.md$'

# Prints the .md paths listed in the FILES block of md2html.py (sorted, unique).
listed_files() {
  sed -n '/^FILES = \[/,/^\]/p' "$MD2HTML" | grep -oE '"[^"]+\.md"' | tr -d '"' | sort -u
}

# Prints Markdown files that exist in the repo but are not in md2html.py FILES.
audit_unlisted_md() {
  comm -23 <(git ls-files '*.md' | grep -vE "$NOT_PUBLISHED_RE" | sort) <(listed_files)
}

# Prints FILES entries whose Markdown source no longer exists.
audit_dangling_files() {
  local f
  listed_files | while IFS= read -r f; do
    [ -e "$f" ] || echo "$f"
  done
}

# Prints "page -> missing target" for every relative link in docs HTML that
# does not resolve (Antora output under docs/book/site is skipped).
audit_broken_links() {
  python3 - <<'PY'
import re, sys
from pathlib import Path
from urllib.parse import unquote

root = Path("docs")
pat = re.compile(r'''(?:href|src)="([^"]+)"''')
for page in sorted(root.rglob("*.html")):
    if "book/site" in page.as_posix():
        continue
    for target in pat.findall(page.read_text(encoding="utf-8", errors="ignore")):
        if re.match(r"^(https?:|mailto:|data:|javascript:|#|//)", target):
            continue
        path = unquote(target.split("#")[0].split("?")[0])
        if not path:
            continue
        dest = (page.parent / path).resolve()
        if dest.is_dir():
            dest = dest / "index.html"
        if not dest.exists():
            print(f"{page.as_posix()} -> {target}")
PY
}

run_audit() {
  local unlisted dangling broken
  unlisted="$(audit_unlisted_md)"
  dangling="$(audit_dangling_files)"
  broken="$(audit_broken_links)"

  echo ""
  echo "Site audit:"
  echo "  Markdown not in md2html.py FILES: $(echo -n "$unlisted" | grep -c . || true)"
  echo "  FILES entries with no source:     $(echo -n "$dangling" | grep -c . || true)"
  echo "  broken links in docs HTML:        $(echo -n "$broken" | grep -c . || true)"
  if [ -n "$unlisted" ]; then
    echo ""; echo "Add to FILES + nav (or to NOT_PUBLISHED_RE in this script):"
    echo "$unlisted" | sed 's/^/  - /'
  fi
  if [ -n "$dangling" ]; then
    echo ""; echo "Remove from FILES (source deleted):"
    echo "$dangling" | sed 's/^/  - /'
  fi
  if [ -n "$broken" ]; then
    echo ""; echo "Broken links:"
    echo "$broken" | sed 's/^/  - /'
  fi
  # Only the landing page is a hard failure. Other pages carry known link
  # problems (root-level docs use repo-root-relative paths) that are tracked
  # separately, so they are reported but do not fail the check.
  AUDIT_PROBLEMS=$(( $(echo -n "$unlisted" | grep -c . || true) \
    + $(echo -n "$dangling" | grep -c . || true) \
    + $(echo "$broken" | grep -c '^docs/index\.html ' || true) ))
}

# --- 1. Detect changes on main -----------------------------------------------
echo "Fetching origin..."
git fetch origin main --quiet

changed_md="$(git diff --name-only "HEAD...$UPSTREAM" -- '*.md' | sort)"

if [ -z "$changed_md" ]; then
  echo "No Markdown changes on $UPSTREAM since the last sync."
  run_audit
  if $CHECK_ONLY || [ "$BOOK_MODE" != "force" ]; then
    exit $(( AUDIT_PROBLEMS > 0 ? 1 : 0 ))
  fi
fi

# Files published by md2html.py (quoted *.md strings in the FILES list).
published="$(listed_files)"

published_changed="$(comm -12 <(echo "$changed_md") <(echo "$published"))"
unpublished_changed="$(comm -23 <(echo "$changed_md") <(echo "$published"))"

# Of the unpublished ones, hide paths that are never documentation.
unpublished_changed="$(echo "$unpublished_changed" \
  | grep -vE '^(\.github/|\.skills/|\.bob/|openspec/|tests/|frontend/|src/|docker/|examples/)' || true)"

# Regex matching a repo path only when it is not the tail of a longer path
# (so "README.md" does not match "docs/integrations/vault/README.md").
path_regex() {
  local escaped
  escaped="$(printf '%s' "$1" | sed 's/[][\.*^$+?(){}|]/\\&/g')"
  printf '(^|[^A-Za-z0-9_./-])%s' "$escaped"
}

# Changed files that a book chapter points readers to.
book_changed=""
if [ -n "$published_changed" ]; then
  while IFS= read -r f; do
    if grep -qsE -- "$(path_regex "$f")" "$CHAPTERS_DIR"/*.adoc; then
      book_changed+="$f"$'\n'
    fi
  done <<< "$published_changed"
fi

echo ""
echo "Markdown changed on $UPSTREAM:"
echo "  total:                       $(echo "$changed_md" | grep -c . || true)"
echo "  published (HTML regenerated): $(echo "$published_changed" | grep -c . || true)"
echo "  referenced by book chapters:  $(echo -n "$book_changed" | grep -c . || true)"

if [ -n "$published_changed" ]; then
  echo ""
  echo "Published files that changed:"
  echo "$published_changed" | sed 's/^/  - /'
fi

if [ -n "$book_changed" ]; then
  echo ""
  echo "Referenced by a book chapter (review the chapter text):"
  while IFS= read -r f; do
    [ -z "$f" ] && continue
    chapters="$(grep -lE -- "$(path_regex "$f")" "$CHAPTERS_DIR"/*.adoc | xargs -n1 basename | tr '\n' ' ')"
    echo "  - $f  ->  $chapters"
  done <<< "$book_changed"
fi

if [ -n "$unpublished_changed" ]; then
  echo ""
  echo "Changed but NOT in $MD2HTML FILES (add them if they should be published):"
  echo "$unpublished_changed" | sed 's/^/  - /'
fi

if $CHECK_ONLY; then
  run_audit
  echo ""
  echo "--check: no changes made."
  exit $(( AUDIT_PROBLEMS > 0 ? 1 : 0 ))
fi

# --- 2. Merge origin/main ----------------------------------------------------
if [ -n "$changed_md" ] || ! git merge-base --is-ancestor "$UPSTREAM" HEAD; then
  echo ""
  echo "Merging $UPSTREAM into $DOCS_BRANCH..."
  if ! git merge --no-edit -s ort "$UPSTREAM" \
       -m "chore(docs/main): merge main into docs/main to sync updated source files"; then
    echo "" >&2
    echo "ERROR: merge conflict. Resolve it, commit, then re-run this script." >&2
    echo "       (git merge --abort to cancel)" >&2
    exit 1
  fi
fi

# --- 3. Regenerate HTML from Markdown ----------------------------------------
echo ""
echo "Regenerating HTML from Markdown..."
if ! python3 -c "import markdown" 2>/dev/null; then
  echo "ERROR: python package 'markdown' missing. Run: pip install markdown" >&2
  exit 1
fi
python3 "$MD2HTML" --all

# --- 4. Rebuild the Antora book when affected --------------------------------
build_book=false
case "$BOOK_MODE" in
  force) build_book=true ;;
  auto)  [ -n "$book_changed" ] && build_book=true ;;
  skip)  build_book=false ;;
esac

if $build_book; then
  echo ""
  echo "Rebuilding Antora book..."
  ./docs/book/build-site.sh
else
  echo ""
  echo "Antora book not rebuilt (no chapter-referenced files changed; use --book to force)."
fi

# --- 5. Commit regenerated output --------------------------------------------
git add docs/
if git diff --staged --quiet; then
  echo ""
  echo "No generated output changed. Nothing to commit."
else
  git commit -s -m "docs(site): regenerate HTML from updated Markdown"
fi

echo ""
echo "Done. Review with: git log --oneline -5 && git show --stat HEAD"
echo "Publish with:      git push origin $DOCS_BRANCH"
