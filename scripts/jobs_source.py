"""Read the published jobs.pydemia.ai NKLCB export as LightRAG documents."""

import json
from dataclasses import dataclass
from io import TextIOWrapper
from pathlib import Path
from typing import Any, TextIO
from urllib.parse import quote, urlsplit
from zipfile import ZipFile


SITE_URL = "https://jobs.pydemia.ai"
ARCHIVE_INDEX = "https://www.nklcb.net/jobList"
DEFAULT_INPUT = Path(__file__).resolve().parents[1] / "nklcb-job-data.zip"


@dataclass(frozen=True)
class JobDocument:
    id: str
    source_url: str
    text: str
    metadata: dict[str, Any]


def _read_rows(stream: TextIO, path: str) -> dict[str, dict[str, Any]]:
    rows = {}
    for line_number, line in enumerate(stream, start=1):
        if not line.strip():
            continue
        location = f"{path}:{line_number}"
        try:
            row = json.loads(line)
        except json.JSONDecodeError as error:
            raise ValueError(f"{location}: {error.msg}") from error
        job_id = row.get("_id") if isinstance(row, dict) else None
        if not isinstance(job_id, str) or not job_id.strip():
            raise ValueError(f"{location}: expected a posting with a nonempty _id")
        if job_id in rows:
            raise ValueError(f"{location}: duplicate posting ID {job_id}")
        rows[job_id] = row
    return rows


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _field(value: Any, key: str) -> Any:
    return value.get(key) if isinstance(value, dict) else None


def _body(value: Any) -> str:
    if isinstance(value, list):
        return "\n".join(filter(None, map(_body, value)))
    if isinstance(value, dict):
        if "title" in value and "content" in value:
            return "\n".join(filter(None, (_text(value["title"]), _body(value["content"]))))
        return "\n".join(f"{key}\n{text}" for key, entry in value.items() if (text := _body(entry)))
    return _text(value)


def _sections(post: dict[str, Any]) -> list[str]:
    paragraphs = []
    for section in post.get("content") or []:
        if isinstance(section, dict):
            heading = _text(section.get("title")) or "공고 본문"
            body = _body([section.get(key) for key in ("content", "list", "content2", "list2")])
        else:
            heading, body = "공고 본문", _body(section)
        if body:
            paragraphs.append(f"{heading}\n{body}")
    return paragraphs


def _date(value: Any) -> str:
    date = _text(value)
    return f"{date[:4]}-{date[4:6]}-{date[6:]}" if len(date) == 8 and date.isdigit() else date


def _web_url(value: Any) -> str:
    url = _text(value)
    try:
        parts = urlsplit(url)
    except ValueError:
        return ""
    if parts.scheme in ("http", "https") and parts.hostname and parts.username is None:
        return url
    return ""


def _document(job_id: str, row: dict[str, Any], post: dict[str, Any]) -> JobDocument:
    title = _text(row.get("title"))
    if not title:
        raise ValueError(f"Posting {job_id} has no title")

    company = row.get("company")
    company_group = _text(_field(company, "kr")) or _text(_field(company, "en"))
    position = row.get("position")
    dates = row.get("date")
    archive_url = f"{ARCHIVE_INDEX}/post/{quote(job_id, safe='')}"
    source_url = _web_url(_field(post.get("origin"), "url")) or archive_url
    content = _sections(post)
    summary = _text(post.get("summaryAI")) or _text(row.get("summaryAI"))
    metadata = {
        "id": job_id,
        "dataset_url": SITE_URL,
        "archive_url": archive_url,
        "source_url": source_url,
        "title": title,
        "company": _text(row.get("companyDetail")) or company_group,
        "company_group": company_group,
        "position": _text(_field(position, "kr")) or _text(_field(position, "en")),
        "position_detail": _text(_field(row.get("positionDetail"), "name")),
        "experience": _text(_field(row.get("entryLevel"), "name")),
        "employment_type": _text(row.get("employmentType")),
        "listed_on": _date(_field(dates, "create")),
        "opens_on": _date(_field(_field(dates, "start"), "ymd")),
        "closes_on": _date(_field(_field(dates, "end"), "ymd")),
        "open_ended": _field(dates, "infinity") is True,
        "has_detail": bool(content),
        "has_summary": bool(summary),
    }
    labels = {
        "id": "공고 ID",
        "title": "공고 제목",
        "company": "모집 회사",
        "company_group": "기업 그룹",
        "position": "직무",
        "position_detail": "세부 직무",
        "experience": "경력 구분",
        "employment_type": "고용 형태",
        "listed_on": "등록일",
        "opens_on": "접수 시작일",
        "closes_on": "접수 마감일",
        "archive_url": "수집처 공고",
        "source_url": "원문 URL",
    }
    header = [f"{label}: {metadata[key]}" for key, label in labels.items() if metadata[key]]
    if metadata["open_ended"]:
        header.append("접수 마감 유형: 상시 모집")
    if summary:
        content.append(f"출처 제공 AI 요약\n{summary}")
    return JobDocument(job_id, source_url, "\n\n".join(["\n".join(header), *content]), metadata)


def load_jobs(input_path: Path = DEFAULT_INPUT) -> list[JobDocument]:
    """Load all postings from the published ZIP or an extracted export directory."""
    if input_path.is_dir():
        with (input_path / "list.jsonl").open(encoding="utf-8-sig") as stream:
            listings = _read_rows(stream, str(input_path / "list.jsonl"))
        with (input_path / "posts.jsonl").open(encoding="utf-8-sig") as stream:
            posts = _read_rows(stream, str(input_path / "posts.jsonl"))
    else:
        with ZipFile(input_path) as archive:
            with TextIOWrapper(archive.open("list.jsonl"), encoding="utf-8-sig") as stream:
                listings = _read_rows(stream, f"{input_path}!list.jsonl")
            with TextIOWrapper(archive.open("posts.jsonl"), encoding="utf-8-sig") as stream:
                posts = _read_rows(stream, f"{input_path}!posts.jsonl")

    if not listings and not posts:
        raise ValueError(f"No job postings found in {input_path}")
    return [
        _document(job_id, listings.get(job_id) or posts[job_id], posts.get(job_id, {}))
        for job_id in dict.fromkeys([*listings, *posts])
    ]
