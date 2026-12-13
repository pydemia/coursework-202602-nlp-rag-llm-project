"""Snapshot AI Letter's public Korean jobs HTML (no employer/detail requests).

Run: uv run --no-project python scripts/crawl_ailetter.py --output-dir data/ailetter
Only rows rendered in public HTML are collected; company-level advertised counts
are not expanded into invented postings. A fresh snapshot replaces jobs.jsonl.
"""

import argparse
import datetime as dt
import hashlib
from html.parser import HTMLParser
import json
import math
from pathlib import Path
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser


BASE = "https://ailetter.ai.kr"
INDEX = BASE + "/ko/jobs"
USER_AGENT = "coursework-job-collector/1.0 (public AI Letter jobs research)"


class Node:
    def __init__(self, tag="", attrs=(), parent=None):
        self.tag, self.attrs, self.parent = tag, dict(attrs), parent
        self.children = []

    def text(self):
        return " ".join("".join(c.text() if isinstance(c, Node) else c
                                for c in self.children).split())

    def find(self, tag):
        return [n for n in self.walk() if n.tag == tag]

    def walk(self):
        for child in self.children:
            if isinstance(child, Node):
                yield child
                yield from child.walk()


class Document(HTMLParser):
    def __init__(self, text):
        super().__init__(convert_charrefs=True)
        self.root = Node()
        self.current = self.root
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        node = Node(tag, attrs, self.current)
        self.current.children.append(node)
        if tag not in {"area", "base", "br", "col", "embed", "hr", "img", "input",
                       "link", "meta", "param", "source", "track", "wbr"}:
            self.current = node

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)

    def handle_endtag(self, tag):
        node = self.current
        while node.parent:
            if node.tag == tag:
                self.current = node.parent
                return
            node = node.parent

    def handle_data(self, data):
        if self.current.tag not in {"script", "style"}:
            self.current.children.append(data)


def role_links(document):
    roles = {}
    for a in document.root.find("a"):
        url = urllib.parse.urljoin(INDEX, a.attrs.get("href", ""))
        parsed = urllib.parse.urlsplit(url)
        role = urllib.parse.parse_qs(parsed.query).get("r", [None])[0]
        if parsed.netloc == "ailetter.ai.kr" and parsed.path == "/ko/jobs" and role:
            if a.attrs.get("data-track") == "job_filter":
                roles[role] = {"url": url, "label": re.sub(r"\s+\d+곳$", "", a.text())}
    return roles


def parse_jobs(html, page_url, role, role_label):
    document = Document(html)
    rows, diagnostics = [], []
    for anchor in document.root.find("a"):
        if anchor.attrs.get("data-track") != "job_open":
            continue
        headings, paragraphs = anchor.find("h3"), anchor.find("p")
        # Public company groups are not independent postings. Only explicitly
        # titled outbound rows count; descendants (e.g. details) are walked too.
        if not paragraphs:
            diagnostics.append({"kind": "untitled_job_link", "text": anchor.text()})
            continue
        title = paragraphs[0].text()
        company = headings[0].text() if headings else anchor.attrs.get("data-job-company", "")
        href = anchor.attrs.get("href", "")
        if not title or not company or urllib.parse.urlsplit(href).scheme not in {"http", "https"}:
            diagnostics.append({"kind": "ambiguous_job_row", "text": anchor.text()})
            continue
        metadata = paragraphs[1].text() if len(paragraphs) > 1 else ""
        parts = metadata.split(" · ")
        count = re.search(r"공고\s*(\d+)건", metadata)
        link_label = paragraphs[-1].text() if len(paragraphs) > 2 else ""
        career_home = "채용 사이트" in link_label or urllib.parse.urlsplit(href).path in {"", "/"}
        identity = json.dumps([company, title, href], ensure_ascii=False, separators=(",", ":"))
        row = {
            "_id": "ailetter:" + hashlib.sha256(identity.encode()).hexdigest()[:24],
            "source": "ailetter", "provider": "AI Letter", "title": title, "company": company,
            "roles": [role], "role_labels": [role_label],
            "experience": parts[0] if parts else None,
            "locations": [parts[1]] if len(parts) > 1 and not parts[1].startswith("공고") else [],
            "listed_url": href, "detail_url": None if career_home else href,
            "link_kind": "career_home" if career_home else "listed_posting_unverified",
            "source_page_url": page_url, "source_page_urls": [page_url],
            "public_metadata": [{"source_page_url": page_url, "role": role,
                                 "text": metadata, "link_label": link_label,
                                 "advertised_company_posting_count": int(count[1]) if count else None}],
            "content_coverage": "public_listing_only",
        }
        rows.append(row)
    return document, rows, diagnostics


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Fetcher:
    def __init__(self, delay, retries):
        self.delay, self.retries, self.last = delay, retries, 0
        self.opener = urllib.request.build_opener(NoRedirect())

    def get(self, url):
        parsed = urllib.parse.urlsplit(url)
        if (parsed.scheme != "https" or parsed.netloc != "ailetter.ai.kr"
                or parsed.path not in {"/ko/jobs", "/robots.txt"}):
            raise ValueError("Only AI Letter public jobs HTML and robots.txt may be fetched")
        for attempt in range(self.retries + 1):
            time.sleep(max(0, self.delay - (time.monotonic() - self.last)))
            self.last = time.monotonic()
            try:
                request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "text/html,text/plain"})
                with self.opener.open(request, timeout=45) as response:
                    return response.read().decode("utf-8")
            except (urllib.error.URLError, TimeoutError) as error:
                if isinstance(error, urllib.error.HTTPError) and error.code not in {429, 500, 502, 503, 504}:
                    raise
                if attempt == self.retries:
                    raise
                time.sleep(min(30, 2 ** (attempt + 1)))


def write_json(path, value):
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=Path("data/ailetter"))
    parser.add_argument("--delay", type=float, default=1.5)
    parser.add_argument("--retries", type=int, default=3)
    args = parser.parse_args()
    if not math.isfinite(args.delay) or args.delay < 1 or args.retries < 0:
        parser.error("--delay must be at least 1 second; --retries must be nonnegative")
    args.output_dir.mkdir(parents=True, exist_ok=True)
    target = args.output_dir / "jobs.jsonl"
    meta_target = args.output_dir / "meta.json"
    meta = {"source": "ailetter", "started_at": dt.datetime.now(dt.timezone.utc).isoformat(),
            "index_url": INDEX, "user_agent": USER_AGENT, "pages": [], "failures": [],
            "diagnostics": [], "status": "running", "coverage": "Public listing HTML only; employer pages and full descriptions are not requested."}
    fetcher = Fetcher(args.delay, args.retries)
    jobs = {}
    try:
        robots_text = fetcher.get(BASE + "/robots.txt")
        robots = urllib.robotparser.RobotFileParser()
        robots.parse(robots_text.splitlines())
        meta["robots"] = {"url": BASE + "/robots.txt", "text": robots_text}
        if not robots.can_fetch(USER_AGENT, INDEX):
            raise RuntimeError("robots.txt disallows public jobs collection")
        index_html = fetcher.get(INDEX)
        roles = role_links(Document(index_html))
        if not roles:
            raise RuntimeError("No public role filter links found; markup may have changed")
        meta["roles"] = roles
        meta["index_sha256"] = hashlib.sha256(index_html.encode()).hexdigest()
        queue = list(roles.items())
        seen_urls = set()
        for role, info in queue:
            url = info["url"]
            if url in seen_urls:
                continue
            seen_urls.add(url)
            try:
                if not robots.can_fetch(USER_AGENT, url):
                    raise RuntimeError("robots.txt disallows role URL")
                html = fetcher.get(url)
                document, rows, diagnostics = parse_jobs(html, url, role, info["label"])
                # Follow only the site's published junior toggle for this role.
                for anchor in document.root.find("a"):
                    junior_url = urllib.parse.urljoin(url, anchor.attrs.get("href", ""))
                    parsed = urllib.parse.urlsplit(junior_url)
                    query = urllib.parse.parse_qs(parsed.query)
                    if (anchor.attrs.get("data-track") == "job_junior"
                            and parsed.netloc == "ailetter.ai.kr" and parsed.path == "/ko/jobs"
                            and query.get("r") == [role] and query.get("new") == ["1"]):
                        queue.append((role, {"url": junior_url, "label": info["label"]}))
                empty_junior = (urllib.parse.parse_qs(urllib.parse.urlsplit(url).query).get("new") == ["1"]
                                and role not in role_links(document)
                                and any(a.attrs.get("data-track") == "job_junior"
                                        and a.attrs.get("aria-pressed") == "true"
                                        for a in document.root.find("a")))
                if not rows and not empty_junior:
                    raise RuntimeError("No titled public job rows found; markup may have changed")
                if empty_junior:
                    diagnostics.append({"kind": "empty_junior_role", "role": role,
                                        "reason": "Active public junior filter omits this role"})
                meta["pages"].append({"url": url, "role": role, "rows": len(rows),
                                      "sha256": hashlib.sha256(html.encode()).hexdigest()})
                meta["diagnostics"].extend(dict(d, source_page_url=url) for d in diagnostics)
                for row in rows:
                    existing = jobs.setdefault(row["_id"], row)
                    if existing is not row:
                        for key in ("roles", "role_labels", "locations", "source_page_urls", "public_metadata"):
                            existing[key].extend(v for v in row[key] if v not in existing[key])
                print(f"{role}: {len(rows)} rows", file=sys.stderr)
            except Exception as error:
                meta["failures"].append({"url": url, "error": str(error)})
        if not jobs:
            raise RuntimeError("No public job postings were collected")
        meta["status"] = "partial" if meta["failures"] else "complete"
        if meta["status"] == "complete" or not target.exists():
            temporary = target.with_suffix(".jsonl.tmp")
            temporary.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n"
                                          for row in sorted(jobs.values(), key=lambda row: row["_id"])), encoding="utf-8")
            temporary.replace(target)
        else:
            meta_target = args.output_dir / "last_attempt.json"
    except Exception as error:
        if target.exists():
            meta_target = args.output_dir / "last_attempt.json"
        meta["status"] = "failed"
        meta["failures"].append({"url": INDEX, "error": str(error)})
        print(str(error), file=sys.stderr)
    finally:
        meta["finished_at"] = dt.datetime.now(dt.timezone.utc).isoformat()
        meta["job_count"] = len(jobs)
        meta["full_text_count"] = 0
        meta["career_home_link_count"] = sum(j["link_kind"] == "career_home" for j in jobs.values())
        write_json(meta_target, meta)
    return 0 if meta["status"] == "complete" else 1


if __name__ == "__main__":
    sys.exit(main())
