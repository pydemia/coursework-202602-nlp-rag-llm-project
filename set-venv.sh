#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"

if [[ "${1:-}" == "--help" || "${1:-}" == "-h" ]]; then
    printf '%s\n' 'Usage: ./set-venv.sh' 'JOBS_PYTHON=/path/to/python3.12  Optional interpreter for creating .venv'
    exit 0
fi
if (( $# )); then
    printf '%s\n' 'Usage: ./set-venv.sh' >&2
    exit 2
fi

supported_python() {
    "$1" -c 'import sys; sys.exit(sys.version_info < (3, 11))' >/dev/null 2>&1
}

venv_python=.venv/bin/python
if [[ ! -x "$venv_python" ]]; then
    if [[ -f .venv/Scripts/python.exe ]]; then
        printf '%s\n' '.venv is a Windows environment. Use a separate checkout or move it before creating a Bash .venv.' >&2
        exit 1
    fi
    interpreter="${JOBS_PYTHON:-}"
    if [[ -z "$interpreter" ]]; then
        for candidate in python3.12 "${HOME:-}/conda/bin/python" python3 python3.13 python3.11 python; do
            if supported_python "$candidate"; then
                interpreter="$candidate"
                break
            fi
        done
    fi
    if [[ -z "$interpreter" ]] || ! supported_python "$interpreter"; then
        printf '%s\n' 'Python 3.11+ with venv support required. Set JOBS_PYTHON to a Python 3.12 executable.' >&2
        exit 1
    fi
    "$interpreter" -m venv .venv
elif ! supported_python "$venv_python"; then
    printf '%s\n' 'Existing .venv must use Python 3.11+. Move it before creating a new environment.' >&2
    exit 1
fi

"$venv_python" -m pip install --disable-pip-version-check -r requirements-lightrag.txt
"$venv_python" -m pip check
