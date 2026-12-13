#!/usr/bin/env bash
# Launch the persistent jobs workspace from PowerShell with:
# wsl -d Ubuntu -- bash scripts/start_jobs_lightrag.sh
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."

# Keep downloaded dependencies and model weights off the Windows system drive.
runtime="${JOBS_RUNTIME_DIR:-/dev/shm/jobs-lightrag-runtime}"
export JOBS_EMBEDDING_DIR="${JOBS_EMBEDDING_DIR:-/dev/shm/jobs-lightrag-model}"
mkdir -p "$runtime"
if [[ ! -x "$runtime/venv/bin/python" ]]; then
    for interpreter in python3.13 python3.12 python3.11 "$HOME/conda/bin/python" python3; do
        if "$interpreter" -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null; then
            "$interpreter" -m venv "$runtime/venv"
            break
        fi
    done
fi
python_bin="$runtime/venv/bin/python"
if [[ ! -x "$python_bin" ]]; then
    echo "Python 3.11 or newer with venv support is required." >&2
    exit 1
fi
requirements_hash=$(sha256sum requirements-lightrag.txt | cut -d' ' -f1)
if [[ ! -f "$runtime/requirements-$requirements_hash" ]]; then
    TMPDIR="$runtime" "$python_bin" -m pip install --disable-pip-version-check --no-cache-dir -q -r requirements-lightrag.txt
    touch "$runtime/requirements-$requirements_hash"
fi

index="${JOBS_INDEX_DIR:-/dev/shm/jobs-lightrag-index}"
if [[ ! -f "$index/jobs-source.json" ]]; then
    if [[ -f data/lightrag/jobs-index.tar.gz ]]; then
        "$python_bin" - "$index" <<'PY'
from pathlib import Path
import sys
import tarfile
import tempfile

dest = Path(sys.argv[1]).resolve()
dest.parent.mkdir(parents=True, exist_ok=True)
with tempfile.TemporaryDirectory(dir=dest.parent) as temp:
    stage = Path(temp) / "index"
    with tarfile.open("data/lightrag/jobs-index.tar.gz", "r:gz") as archive:
        archive.extractall(stage, filter="data")
    if not (stage / "jobs-source.json").is_file():
        raise ValueError("The archived jobs workspace is incomplete")
    stage.rename(dest)
PY
    else
        "$python_bin" scripts/jobs_index.py --working-dir "$index"
    fi
fi
exec "$python_bin" scripts/jobs_serve.py --working-dir "$index" "$@"
