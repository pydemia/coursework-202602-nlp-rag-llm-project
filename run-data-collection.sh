#!/usr/bin/env bash
set -euo pipefail

usage() {
    cat <<'EOF'
Usage: ./run-data-collection.sh [nklcb|ailetter] [crawler options]

Collect NKLCB jobs by default, or select ailetter for AI Letter jobs.
Output is written to outputs/nklcb or outputs/ailetter in the repository.
Pass --output-dir PATH to choose a different directory. Relative paths are
resolved from the repository root.

  ./run-data-collection.sh nklcb --skip-posts
  ./run-data-collection.sh ailetter --help
EOF
}

source_name=nklcb
case "${1-}" in
    -h|--help)
        usage
        exit 0
        ;;
    nklcb|ailetter)
        source_name=$1
        shift
        ;;
    -*|'')
        ;;
    *)
        printf 'Unknown data source: %s. Use nklcb or ailetter.\n' "$1" >&2
        exit 2
        ;;
esac

cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
python=.venv/bin/python
if [[ ! -x "$python" ]]; then
    printf 'Python environment not found. Run ./set-venv.sh from the repository root first.\n' >&2
    exit 1
fi

exec "$python" "scripts/crawl_${source_name}.py" --output-dir "outputs/${source_name}" "$@"
