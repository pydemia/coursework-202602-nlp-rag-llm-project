# 채용 공고 수집과 LightRAG 구축

자연어처리와 RAG 과제의 공고 수집 및 인덱스 구축 코드다. 네카라쿠배(NKLCB)에서 목록과 상세를 수집해 LightRAG 검색 인덱스를 만들고, AI Letter의 공개 목록은 별도로 수집한다.

## 제출 데이터

저장소를 내려받거나 제출 ZIP을 풀면 기존 수집본으로 바로 인덱스를 구축할 수 있다. `nklcb-job-data.zip`은 제출 실험에 사용한 원본 ZIP이다.

| 파일 | 내용 |
| --- | --- |
| [nklcb-job-data.zip](nklcb-job-data.zip) | 2026년 11월 30일 수집본. 목록·상세 각 7,178행, 실패 0건, 수집 메타데이터 |
| [AI Letter 목록](data/ailetter/jobs.jsonl) · [메타데이터](data/ailetter/meta.json) | 2026년 12월 5일 공개 목록 474건 |
| [공고 500건 입력](data/evaluation/postings_500.jsonl) | 일반 RAG 비교에 사용한 개발 직군 공고의 본문·메타데이터 |
| [수작업 정답 150건](data/evaluation/gold_entities_150.jsonl) | 500건 중 수작업 라벨이 있는 공고의 필수·우대 기술 |
| [LightRAG 500건](data/evaluation/lightrag_entities_500.jsonl) · [정답과 같은 150건](data/evaluation/lightrag_entities_150.jsonl) | 기존 인덱스가 저장한 공고·회사·직무 엔티티 |
| [LightRAG 전체 노드](data/lightrag/entities.csv) | 기존 인덱스의 공고·회사·직무 노드 7,284개 |

원본 ZIP에는 `list.jsonl`, `posts.jsonl`, `failed.jsonl`, `meta.json`이 들어 있다. ZIP의 SHA-256은 `a4bee41c2631dd2e4241878ae5af19a9bc8981c20d979c4fa29c3828854023b5`이다. AI Letter와 평가용 JSONL은 데이터 제출·비교에 포함되고, 기존 전체 인덱스는 네카라쿠배 ZIP에서 다시 만들 수 있다.

## Python 코드

| 코드 | 역할 |
| --- | --- |
| [crawl_nklcb.py](scripts/crawl_nklcb.py) | 네카라쿠배 목록·상세 수집, 공고 ID 중복 제거 및 상세 수집 재개 |
| [crawl_ailetter.py](scripts/crawl_ailetter.py) | AI Letter 직무별 공개 목록과 링크 수집 |
| [jobs_source.py](scripts/jobs_source.py) · [jobs_index.py](scripts/jobs_index.py) | 공고 본문·메타데이터 변환, 지식 그래프 및 벡터 인덱스 구축 |
| [jobs_embedding.py](scripts/jobs_embedding.py) | 다국어 E5 임베딩 및 벡터 정규화 |
| [jobs_serve.py](scripts/jobs_serve.py) · [jobs_codex.py](scripts/jobs_codex.py) | 로컬 WebUI 실행과 Codex 질의 연동 |

## 1. 기존 데이터로 LightRAG 인덱스 구축

Python 3.12에서 저장소 루트를 기준으로 실행한다.

```sh
python -m venv .venv
```

가상환경을 만든 뒤 Linux·WSL에서는 `source .venv/bin/activate`, PowerShell에서는 `.\.venv\Scripts\Activate.ps1`로 활성화한다.

```sh
python -m pip install -r requirements-lightrag.txt
python scripts/jobs_index.py --input nklcb-job-data.zip --working-dir data/lightrag/index
```

워크스페이스 이름은 `jobs`다. 공고 ID로 목록과 상세를 합쳐 문서 및 공고 노드를 만들고, 회사와 직무는 구조화된 수집 필드에서 가져온다. 회사·직무 연결은 `ainsert_custom_kg`로 저장한다. 임베딩은 `Xenova/multilingual-e5-small`의 고정 ONNX 리비전(`761b726dd34fb83930e26aab4e9ac3899aa1fa78`)을 사용한다. 첫 실행은 모델과 토크나이저를 Hugging Face에서 내려받는다. 벡터는 최대 512토큰에서 패딩을 제외하고 합산한 뒤 L2 정규화한 384차원 값이다.

구축을 마치면 출력 경로의 `jobs-source.json`에서 입력 SHA-256과 공고·노드·관계 수를 확인할 수 있다. 같은 입력 ZIP과 출력 경로로 재실행하면 기존 집계를 읽는다. 다른 스냅샷은 새 출력 경로에 구축한다. 제출 실험의 인덱스에는 공고 7,178건, 그래프 노드 7,284개, 관계 14,333개가 있었다.

## 2. 로컬 WebUI

```sh
python scripts/jobs_serve.py --working-dir data/lightrag/index
```

[로컬 WebUI](http://127.0.0.1:9621/webui/)에서 문서와 그래프를 확인한다. 인덱스 구축에는 Codex 로그인이 필요하지 않으며, 질의 생성에는 `gpt-6.1-terra`에 접근할 수 있는 ChatGPT 계정으로 Codex CLI에 로그인해야 한다. 다른 사용 가능한 Codex 모델은 실행 시 `--codex-model`로 지정한다. WSL에서 Windows Codex CLI를 쓰는 환경에서는 [시작 스크립트](scripts/start_jobs_lightrag.sh)도 제공한다.

## 3. 수집 코드 실행 방법

두 수집기는 Python 표준 라이브러리를 사용한다. 수집을 재현하는 경우 별도 폴더에 저장할 수 있다.

```sh
python scripts/crawl_nklcb.py --output-dir data/nklcb --workers 4 --list-delay 0.2
python scripts/crawl_ailetter.py --output-dir outputs/ailetter --delay 1.5
```

- **네카라쿠배**는 `list.jsonl`, `posts.jsonl`, `failed.jsonl`, `meta.json`을 출력한다. 같은 폴더에서 재실행하면 이미 저장한 상세 공고 ID를 건너뛴다. `--skip-posts`는 목록 수집만 실행한다. 목록을 가져오는 Next.js 액션 ID는 출처 사이트 재배포 시 바뀔 수 있다.
- **AI Letter**는 `jobs.jsonl`과 `meta.json`에 공개 목록의 메타데이터와 채용 링크를 저장한다. 2026년 12월 13일 점검에서 출처의 공개 목록은 HTTP 404를 반환했다.

수집을 재현해 만든 네카라쿠배 JSONL을 인덱스에 쓰려면 아래 명령으로 별도의 입력 ZIP을 만든 뒤 `--input`에 지정한다.

```sh
python -m zipfile -c data/nklcb/nklcb-new.zip data/nklcb/list.jsonl data/nklcb/posts.jsonl
```
