#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"

usage() {
    cat <<'EOF'
Usage: ./run-lightrag.sh [--build-only] [--input ZIP] [--working-dir DIR]
                        [--port PORT] [--codex-model MODEL]
Default input: nklcb-job-data.zip
Default index: data/lightrag/index
Setup: ./set-venv.sh
EOF
}

input=nklcb-job-data.zip
index=data/lightrag/index
port=9621
build_only=false
model_args=()
while (( $# )); do
    case "$1" in
        -h|--help)
            usage
            exit 0
            ;;
        --build-only)
            build_only=true
            shift
            ;;
        --input|--working-dir|--port|--codex-model)
            if (( $# < 2 )) || [[ -z "$2" || "$2" == --* ]]; then
                printf 'Missing value for %s\n' "$1" >&2
                exit 2
            fi
            case "$1" in
                --input) input="$2" ;;
                --working-dir) index="$2" ;;
                --port) port="$2" ;;
                --codex-model) model_args=(--codex-model "$2") ;;
            esac
            shift 2
            ;;
        *)
            printf 'Unknown option: %s\n' "$1" >&2
            usage >&2
            exit 2
            ;;
    esac
done

python_bin=.venv/bin/python
if [[ ! -x "$python_bin" ]]; then
    printf '%s\n' 'Missing .venv. Run ./set-venv.sh first.' >&2
    exit 1
fi
if [[ ! -f "$input" ]]; then
    printf 'Input ZIP not found: %s\n' "$input" >&2
    exit 1
fi

"$python_bin" scripts/jobs_index.py --input "$input" --working-dir "$index"
if [[ "$build_only" == false ]]; then
    exec "$python_bin" scripts/jobs_serve.py --working-dir "$index" --port "$port" "${model_args[@]}"
fi
