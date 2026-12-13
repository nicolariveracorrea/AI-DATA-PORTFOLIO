#!/usr/bin/env bash
# Static verification for the portfolio. It never claims runtime tests passed.
set -Eeuo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

fail=0
say() { printf '\n== %s ==\n' "$*"; }
ok() { printf '  ok  %s\n' "$*"; }
bad() { printf '  FAIL %s\n' "$*" >&2; fail=1; }

PRUNE_DIRS=(.git node_modules .venv '.venv*' .terraform .tmp .data target dist build __pycache__ .pytest_cache .ruff_cache mlruns mlartifacts .local)
prune_expr=()
for d in "${PRUNE_DIRS[@]}"; do
  prune_expr+=( -name "$d" -o )
done
unset 'prune_expr[${#prune_expr[@]}-1]'

say "Shell syntax"
while IFS= read -r -d '' f; do
  if bash -n "$f"; then ok "$f"; else bad "$f"; fi
done < <(find . \( -type d \( "${prune_expr[@]}" \) -prune \) -o -type f -name '*.sh' -print0)

say "Python syntax"
while IFS= read -r -d '' f; do
  if python3 -m py_compile "$f" 2>/dev/null; then ok "$f"; else bad "$f"; fi
done < <(find . \( -type d \( "${prune_expr[@]}" \) -prune \) -o -type f -name '*.py' -print0)

say "JSON syntax"
while IFS= read -r -d '' f; do
  if node -e 'JSON.parse(require("fs").readFileSync(process.argv[1],"utf8"))' "$f" 2>/dev/null; then
    ok "$f"
  else
    bad "$f"
  fi
done < <(find . \( -type d \( "${prune_expr[@]}" \) -prune \) -o \
  -type f -name '*.json' ! -name 'package-lock.json' ! -path '*/fixtures/jobs/invalid.json' -print0)

say "Markdown relative links"
python3 - <<'PY' || fail=1
import os, pathlib, re, sys
root = pathlib.Path('.')
skip_dirs = {'.git', 'node_modules', '.venv', '.terraform', '.tmp', '.data',
             'target', 'dist', 'build', '__pycache__', '.pytest_cache',
             '.ruff_cache', 'mlruns', 'mlartifacts', '.local'}
bad = []
files = []
for dirpath, dirnames, filenames in os.walk(root):
    dirnames[:] = [d for d in dirnames if d not in skip_dirs and not d.startswith('.venv')]
    for name in filenames:
        if not name.endswith('.md'):
            continue
        md = pathlib.Path(dirpath) / name
        files.append(md)
        text = md.read_text(errors='ignore')
        for target in re.findall(r'\[[^\]]*\]\(([^)]+)\)', text):
            if target.startswith(('http://','https://','#','mailto:')):
                continue
            path = (md.parent / target.split('#')[0]).resolve()
            if not path.exists():
                bad.append(f'{md}: {target}')
if bad:
    print('\n'.join('  broken ' + b for b in bad))
    sys.exit(1)
print(f'  ok  {len(files)} markdown files')
PY

say "Project inventory"
for d in projects/*/; do
  [[ -f "$d/README.md" ]] || { bad "$d missing README.md"; continue; }
  printf '  - %s\n' "${d%/}"
done

printf '\n'
if (( fail )); then
  echo "Static verification FAILED" >&2
  exit 1
fi
echo "Static verification passed. Runtime tests are per-project: make -C projects/<name> test"
