"""Serve the jobs index with the native LightRAG WebUI on loopback."""

import argparse
from functools import partial
from pathlib import Path
import sys
from unittest.mock import patch

from jobs_codex import (
    DEFAULT_CODEX_MODEL,
    DEFAULT_CODEX_TIMEOUT,
    codex_complete,
)


LIGHTRAG_VERSION = "1.5.8"
HOST = "127.0.0.1"
DEFAULT_PORT = 9621
WORKSPACE = "jobs"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--working-dir",
        required=True,
        type=Path,
        help="Storage directory that contains the jobs workspace",
    )
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--codex-model", default=DEFAULT_CODEX_MODEL)
    options = parser.parse_args()
    if not 1 <= options.port <= 65535:
        parser.error("--port must be between 1 and 65535")

    import uvicorn
    from lightrag import LightRAG, RoleLLMConfig, __version__

    if __version__ != LIGHTRAG_VERSION:
        parser.error(f"This launcher needs lightrag-hku=={LIGHTRAG_VERSION}")

    from lightrag.api import config, lightrag_server

    from jobs_embedding import make_embedding

    working_dir = options.working_dir.expanduser().resolve()
    native_cli = [
        "lightrag-server",
        "--host", HOST,
        "--port", str(options.port),
        "--working-dir", str(working_dir),
        "--input-dir", str(working_dir / "inputs"),
        "--workspace", WORKSPACE,
        "--workers", "1",
        "--default-ui", "webui",
        "--llm-binding", "openai",
        "--embedding-binding", "openai",
        "--rerank-binding", "null",
    ]
    with patch.object(sys, "argv", native_cli):
        args = config.parse_args()

    embedding = make_embedding()
    args.embedding_model = embedding.model_name
    args.embedding_dim = embedding.embedding_dim
    args.embedding_binding_host = "in-process"
    args.embedding_binding_api_key = ""
    args.llm_model = options.codex_model
    args.llm_binding_host = "in-process"
    args.llm_binding_api_key = None
    args.llm_timeout = int(DEFAULT_CODEX_TIMEOUT)
    args.summary_language = "Korean"
    args.ssl = False
    args.cors_origins = ""
    args.vlm_process_enable = False
    args.kv_storage = config.DefaultRAGStorageConfig.KV_STORAGE
    args.doc_status_storage = config.DefaultRAGStorageConfig.DOC_STATUS_STORAGE
    args.graph_storage = config.DefaultRAGStorageConfig.GRAPH_STORAGE
    args.vector_storage = config.DefaultRAGStorageConfig.VECTOR_STORAGE
    args.config_storage = ""
    config.initialize_config(args, force=True)

    complete = partial(
        codex_complete,
        model=options.codex_model,
        timeout=DEFAULT_CODEX_TIMEOUT,
    )
    rag = None

    def create_rag(**kwargs: object) -> LightRAG:
        nonlocal rag
        kwargs["llm_model_func"] = complete
        kwargs["llm_model_kwargs"] = {}
        kwargs["role_llm_configs"] = {
            spec.name: RoleLLMConfig(
                metadata={
                    "binding": "codex",
                    "model": options.codex_model,
                },
            )
            for spec in lightrag_server.ROLES
        }
        rag = LightRAG(**kwargs)
        return rag

    # The pinned server factory accepts provider names only. Inject client
    # callbacks while it assembles the unmodified application and routes.
    with (
        patch.object(lightrag_server, "LightRAG", create_rag),
        patch.object(
            lightrag_server,
            "create_embedding_function_from_args",
            lambda *_: embedding,
        ),
    ):
        app = lightrag_server.create_app(args)
    if rag is None:
        raise RuntimeError("LightRAG did not initialize the jobs workspace")
    rag.register_role_llm_builder(lambda _role, _metadata: (complete, {}))
    args.llm_binding = "codex"
    args.embedding_binding = "onnx"

    print(f"LightRAG WebUI: http://{HOST}:{options.port}/webui/", flush=True)
    uvicorn.run(app, host=HOST, port=options.port, workers=1)


if __name__ == "__main__":
    main()
