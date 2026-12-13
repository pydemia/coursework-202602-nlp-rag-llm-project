# 채용 공고 수집과 LightRAG 구축

- 과제 범위 — 채용 공고 수집 및 LightRAG 검색 인덱스 구축
- 실행 순서 — 제출 ZIP 압축 해제 → 기존 데이터로 인덱스 구축 → 로컬 WebUI 확인
- [사용방법 가이드](사용방법.md) — Windows PowerShell·Linux·WSL 실행 명령과 결과 확인 기준

## 실행 스크립트

| 스크립트 | 역할 |
| --- | --- |
| [set-venv.sh](set-venv.sh) | 루트 `.venv` 생성 또는 재사용 · LightRAG 의존성 설치 및 확인 |
| [run-lightrag.sh](run-lightrag.sh) | 기존 데이터 ZIP으로 인덱스 구축 · 로컬 WebUI 실행 |
| [run-data-collection.sh](run-data-collection.sh) | 수집처 선택 · 원본 제출 데이터와 분리된 폴더에 결과 저장 |

- Linux·WSL 기본 실행

```bash
bash ./set-venv.sh
bash ./run-lightrag.sh
```

## 제출 데이터

| 파일 | 내용 |
| --- | --- |
| [nklcb-job-data.zip](nklcb-job-data.zip) | 2026년 11월 30일 수집본. 목록·상세 각 7,178행, 실패 0건, 수집 메타데이터 |
| [AI Letter 목록](data/ailetter/jobs.jsonl) · [메타데이터](data/ailetter/meta.json) | 2026년 12월 5일 공개 목록 474건 |
| [공고 500건 입력](data/evaluation/postings_500.jsonl) | 일반 RAG 비교에 사용한 개발 직군 공고의 본문·메타데이터 |
| [수작업 정답 150건](data/evaluation/gold_entities_150.jsonl) | 500건 중 수작업 라벨이 있는 공고의 필수·우대 기술 |
| [LightRAG 500건](data/evaluation/lightrag_entities_500.jsonl) · [정답과 같은 150건](data/evaluation/lightrag_entities_150.jsonl) | 기존 인덱스가 저장한 공고·회사·직무 엔티티 |
| [LightRAG 전체 노드](data/lightrag/entities.csv) | 기존 인덱스의 공고·회사·직무 노드 7,284개 |

- 인덱스 입력 — 제출 실험에 사용한 네카라쿠배 원본 ZIP
- 원본 ZIP 구성
  - `list.jsonl` — 목록
  - `posts.jsonl` — 상세 수집 결과
  - `failed.jsonl` — 상세 수집 실패 기록
  - `meta.json` — 수집 시각과 건수
- 원본 ZIP SHA-256 — `a4bee41c2631dd2e4241878ae5af19a9bc8981c20d979c4fa29c3828854023b5`
- 비교 자료 — AI Letter 공개 목록과 평가용 JSONL

## Python 코드

| 코드 | 역할 |
| --- | --- |
| [crawl_nklcb.py](scripts/crawl_nklcb.py) | 네카라쿠배 목록·상세 수집, 공고 ID 중복 제거 및 상세 수집 재개 |
| [crawl_ailetter.py](scripts/crawl_ailetter.py) | AI Letter 직무별 공개 목록과 링크 수집 |
| [jobs_source.py](scripts/jobs_source.py) · [jobs_index.py](scripts/jobs_index.py) | 공고 본문·메타데이터 변환, 지식 그래프 및 벡터 인덱스 구축 |
| [jobs_embedding.py](scripts/jobs_embedding.py) | 다국어 E5 임베딩 및 벡터 정규화 |
| [jobs_serve.py](scripts/jobs_serve.py) · [jobs_codex.py](scripts/jobs_codex.py) | 로컬 WebUI 실행과 Codex 질의 연동 |

## 구축 기준

- 문서·그래프 — 공고 ID로 목록과 상세 결합 → 공고 노드 생성 → 원본의 회사·직무 필드로 관계 연결
- 저장 방식 — LightRAG `ainsert_custom_kg`로 워크스페이스 `jobs`에 등록
- 임베딩 — `Xenova/multilingual-e5-small` ONNX 리비전 `761b726dd34fb83930e26aab4e9ac3899aa1fa78`
- 벡터 — 최대 512토큰, 패딩 제외 합산 및 L2 정규화, 384차원
- 제출 실험 인덱스 — 공고 7,178건 · 노드 7,284개 · 관계 14,333개
