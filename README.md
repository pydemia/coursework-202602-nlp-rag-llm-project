# 채용 공고 수집과 LightRAG 구축

자연어처리와 RAG 과제의 공고 수집 및 인덱스 구축 코드다. 네카라쿠배(NKLCB)에서 목록과 상세를 수집해 LightRAG 검색 인덱스를 만들고, AI Letter의 공개 목록은 별도로 수집한다.

| 코드 | 역할 |
| --- | --- |
| [crawl_nklcb.py](scripts/crawl_nklcb.py) | 네카라쿠배 목록·상세 수집, 공고 ID 중복 제거 및 상세 수집 재개 |
| [crawl_ailetter.py](scripts/crawl_ailetter.py) | AI Letter 직무별 공개 목록과 링크 수집 |
| [jobs_source.py](scripts/jobs_source.py) · [jobs_index.py](scripts/jobs_index.py) | 공고 본문·메타데이터 변환, 지식 그래프 및 벡터 인덱스 구축 |
| [jobs_embedding.py](scripts/jobs_embedding.py) | 다국어 E5 임베딩 및 벡터 정규화 |
| [jobs_serve.py](scripts/jobs_serve.py) · [jobs_codex.py](scripts/jobs_codex.py) | 로컬 WebUI 실행과 Codex 질의 연동 |

## 1. 수집

Python 3.12에서 저장소 루트를 기준으로 실행한다. 두 수집기는 Python 표준 라이브러리를 사용한다.

```sh
python scripts/crawl_nklcb.py --output-dir data/nklcb --workers 4 --list-delay 0.2
python scripts/crawl_ailetter.py --output-dir data/ailetter --delay 1.5
```

- **네카라쿠배**는 `list.jsonl`(목록), `posts.jsonl`(상세), `failed.jsonl`(상세 실패), `meta.json`(집계)을 출력한다. 같은 출력 경로에서 재실행하면 상세를 이미 저장한 공고 ID를 건너뛴다. 새 시점의 스냅샷을 수집하려면 새 출력 경로를 사용한다. `--skip-posts`는 목록만 수집한다. 목록을 가져오는 Next.js 액션 ID는 출처 사이트 재배포 시 바뀔 수 있다.
- **AI Letter**는 `jobs.jsonl`과 `meta.json`을 출력한다. 공개 목록에서 볼 수 있는 메타데이터와 채용 링크를 모은다. 2026년 12월 5일 수집본에는 474건이 있었으며, 12월 13일 재현 점검에서는 출처의 공개 목록이 HTTP 404를 반환했다.

## 2. LightRAG 인덱스 구축

아래 명령은 네카라쿠배 목록과 상세 JSONL을 ZIP 루트에 담아 구축기에 넘긴다. 이전 스냅샷 ZIP이 있으면 첫 명령을 건너뛰고 그 파일을 `--input`에 지정한다. 가상환경을 만든 뒤 Linux·WSL에서는 `source .venv/bin/activate`, PowerShell에서는 `.\.venv\Scripts\Activate.ps1`로 활성화한다.

```sh
python -m zipfile -c nklcb-job-data.zip data/nklcb/list.jsonl data/nklcb/posts.jsonl
python -m venv .venv
```

```sh
python -m pip install -r requirements-lightrag.txt
python scripts/jobs_index.py --input nklcb-job-data.zip --working-dir data/lightrag/index
```

워크스페이스 이름은 `jobs`다. 공고 ID로 목록과 상세를 합쳐 문서 및 공고 노드를 만들고, 회사와 직무는 구조화된 수집 필드에서 가져온다. 회사·직무 연결은 `ainsert_custom_kg`로 저장한다. 임베딩은 `Xenova/multilingual-e5-small`의 고정 ONNX 리비전(`761b726dd34fb83930e26aab4e9ac3899aa1fa78`)을 사용한다. 첫 실행은 모델과 토크나이저를 Hugging Face에서 내려받는다. 벡터는 최대 512토큰에서 패딩을 제외하고 합산한 뒤 L2 정규화한 384차원 값이다.

구축을 마치면 출력 경로의 `jobs-source.json`에서 입력 SHA-256과 공고·노드·관계 수를 확인할 수 있다. 같은 입력 ZIP과 출력 경로로 재실행하면 기존 집계를 읽는다. 다른 스냅샷은 새 출력 경로에 구축한다. 2026년 11월 30일 제출 실험에 사용한 수집본은 공고 7,178건, 그래프 노드 7,284개, 관계 14,333개였다. 수집 파일과 생성 인덱스는 로컬에 보관한다.

## 3. 로컬 WebUI

```sh
python scripts/jobs_serve.py --working-dir data/lightrag/index
```

[로컬 WebUI](http://127.0.0.1:9621/webui/)에서 문서와 그래프를 확인한다. 인덱스 구축에는 Codex 로그인이 필요하지 않으며, 질의 생성에는 `gpt-6.1-terra`에 접근할 수 있는 ChatGPT 계정으로 Codex CLI에 로그인해야 한다. 다른 사용 가능한 Codex 모델은 실행 시 `--codex-model`로 지정한다. WSL에서 Windows Codex CLI를 쓰는 환경에서는 [시작 스크립트](scripts/start_jobs_lightrag.sh)도 제공한다.
