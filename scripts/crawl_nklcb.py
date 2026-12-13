"""nklcb.net(네카라쿠배) 채용 공고 수집기.

목록은 /jobList 페이지의 Next.js server action `getJobList(page, keyword,
filter)`를 호출해 받고, 상세는 /jobList/post/<id> HTML에 포함된 RSC
payload에서 공고 객체를 꺼낸다. 표준 라이브러리만 사용한다.

출력 (기본 data/nklcb/):
  list.jsonl     목록 API 응답의 공고 객체 (page 순)
  posts.jsonl    상세 공고 객체 (content 섹션, origin URL 포함)
  failed.jsonl   상세 수집 실패 id와 오류
  meta.json      수집 시각, totalSize, 건수

posts.jsonl에 이미 있는 id는 건너뛰므로 중단 후 다시 실행하면 이어서 받는다.
"""

import argparse
import concurrent.futures
import datetime
import json
import pathlib
import re
import sys
import time
import urllib.error
import urllib.request

BASE_URL = "https://www.nklcb.net"
# /jobList page chunk의 createServerReference(..., "getJobList")에서 확인한 값.
# 사이트가 재배포되면 바뀔 수 있다.
GET_JOB_LIST_ACTION_ID = "7fb7542e3c1928ad4444b065a0292d598b1c0b1cd6"
USER_AGENT = "Mozilla/5.0 (compatible; coursework-job-crawler/1.0)"
RSC_CHUNK_PATTERN = re.compile(
    r'self\.__next_f\.push\(\[1,("(?:[^"\\]|\\.)*")\]\)'
)
RSC_ROW_START_PATTERN = re.compile(r"(?:^|\n)[0-9a-f]+:(?=[\[{])")
POST_STATE_MARKER = '"queryKey":["post",'


def request_bytes(request, retries=4):
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return response.read()
        except (urllib.error.URLError, TimeoutError) as error:
            if attempt == retries - 1:
                raise
            if isinstance(error, urllib.error.HTTPError) and error.code < 500:
                if error.code != 429:
                    raise
            time.sleep(2 ** attempt)
    raise AssertionError("unreachable")


def fetch_list_page(page):
    body = json.dumps([page, "", {}]).encode()
    request = urllib.request.Request(
        f"{BASE_URL}/jobList",
        data=body,
        method="POST",
        headers={
            "Next-Action": GET_JOB_LIST_ACTION_ID,
            "Accept": "text/x-component",
            "Content-Type": "text/plain;charset=UTF-8",
            "User-Agent": USER_AGENT,
        },
    )
    text = request_bytes(request).decode("utf-8")
    # 응답은 "0:{...}\n1:{...}" 형태의 RSC 행이고, 1번 행이 action 결과다.
    for line in text.splitlines():
        if line.startswith("1:"):
            return json.loads(line[2:])
    raise ValueError(f"page {page}: action result row not found")


def extract_post(html, post_id):
    # 큰 RSC 행은 여러 push 조각으로 나뉘므로 이어 붙인 stream에서 행을 찾는다.
    # JSON 행 안의 개행은 escape되므로 raw "\n"은 행 경계에서만 나온다.
    stream = "".join(
        json.loads(match.group(1))
        for match in RSC_CHUNK_PATTERN.finditer(html)
    )
    return extract_post_from_rsc(stream, post_id)


def extract_post_from_rsc(stream, post_id):
    decoder = json.JSONDecoder()
    for match in RSC_ROW_START_PATTERN.finditer(stream):
        row_end = stream.find("\n", match.end())
        row = stream[match.end():row_end if row_end != -1 else None]
        if POST_STATE_MARKER not in row:
            continue
        node, _ = decoder.raw_decode(row)
        state = find_dehydrated_state(node)
        if state is None:
            continue
        for query in state["queries"]:
            if query["queryKey"] == ["post", post_id]:
                return query["state"]["data"]["data"]
    raise ValueError(f"post {post_id}: dehydrated post state not found")


def find_dehydrated_state(node):
    if isinstance(node, dict):
        state = node.get("state")
        if isinstance(state, dict) and "queries" in state:
            return state
        children = node.values()
    elif isinstance(node, list):
        children = node
    else:
        return None
    for child in children:
        found = find_dehydrated_state(child)
        if found is not None:
            return found
    return None


def fetch_post(post_id):
    url = f"{BASE_URL}/jobList/post/{post_id}"
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        html = request_bytes(request).decode("utf-8")
    except urllib.error.HTTPError as error:
        if error.code != 500:
            raise
        # 본문 섹션 값이 객체인 공고는 사이트의 HTML 렌더링이 500으로 실패한다.
        # 렌더링 전 데이터인 RSC 응답은 정상이므로 그것을 대신 읽는다.
        rsc_request = urllib.request.Request(
            url, headers={"User-Agent": USER_AGENT, "RSC": "1"}
        )
        stream = request_bytes(rsc_request).decode("utf-8")
        return extract_post_from_rsc(stream, post_id)
    return extract_post(html, post_id)


def read_jsonl_ids(path):
    if not path.exists():
        return set()
    with path.open(encoding="utf-8") as file:
        return {json.loads(line)["_id"] for line in file if line.strip()}


def collect_list(output_dir, delay):
    first = fetch_list_page(1)
    total_size = first["totalSize"]
    limit = first["limit"]
    page_count = -(-total_size // limit)
    print(f"totalSize={total_size}, limit={limit}, pages={page_count}")

    jobs = list(first["data"])
    for page in range(2, page_count + 1):
        time.sleep(delay)
        result = fetch_list_page(page)
        jobs.extend(result["data"])
        if page % 50 == 0:
            print(f"list page {page}/{page_count}", flush=True)

    # 수집 중 공고가 추가되면 page 경계가 밀려 중복이 생길 수 있다.
    seen = set()
    unique_jobs = []
    for job in jobs:
        if job["_id"] not in seen:
            seen.add(job["_id"])
            unique_jobs.append(job)

    with (output_dir / "list.jsonl").open("w", encoding="utf-8") as file:
        for job in unique_jobs:
            file.write(json.dumps(job, ensure_ascii=False) + "\n")
    print(f"list: {len(jobs)} rows, {len(unique_jobs)} unique")
    return total_size, unique_jobs


def collect_posts(output_dir, jobs, workers):
    posts_path = output_dir / "posts.jsonl"
    done_ids = read_jsonl_ids(posts_path)
    pending_ids = [job["_id"] for job in jobs if job["_id"] not in done_ids]
    print(f"posts: {len(done_ids)} done, {len(pending_ids)} pending")

    failures = []
    with (
        posts_path.open("a", encoding="utf-8") as posts_file,
        concurrent.futures.ThreadPoolExecutor(workers) as executor,
    ):
        futures = {
            executor.submit(fetch_post, post_id): post_id
            for post_id in pending_ids
        }
        for index, future in enumerate(
            concurrent.futures.as_completed(futures), 1
        ):
            post_id = futures[future]
            try:
                post = future.result()
            except Exception as error:  # 실패 id를 기록하고 계속 진행
                failures.append({"_id": post_id, "error": repr(error)})
                continue
            posts_file.write(json.dumps(post, ensure_ascii=False) + "\n")
            if index % 500 == 0:
                posts_file.flush()
                print(f"posts {index}/{len(pending_ids)}", flush=True)

    with (output_dir / "failed.jsonl").open("w", encoding="utf-8") as file:
        for failure in failures:
            file.write(json.dumps(failure, ensure_ascii=False) + "\n")
    print(f"posts: {len(failures)} failed")
    return len(read_jsonl_ids(posts_path)), len(failures)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--output-dir", type=pathlib.Path, default=pathlib.Path("data/nklcb")
    )
    parser.add_argument("--list-delay", type=float, default=0.2)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument(
        "--skip-posts", action="store_true", help="목록만 수집한다"
    )
    args = parser.parse_args()

    args.output_dir.mkdir(parents=True, exist_ok=True)
    started_at = datetime.datetime.now(datetime.timezone.utc)
    total_size, jobs = collect_list(args.output_dir, args.list_delay)

    post_count = failed_count = None
    if not args.skip_posts:
        post_count, failed_count = collect_posts(
            args.output_dir, jobs, args.workers
        )

    meta = {
        "source": f"{BASE_URL}/jobList",
        "started_at": started_at.isoformat(),
        "finished_at": datetime.datetime.now(
            datetime.timezone.utc
        ).isoformat(),
        "total_size": total_size,
        "list_count": len(jobs),
        "post_count": post_count,
        "failed_count": failed_count,
    }
    (args.output_dir / "meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return 0 if not failed_count else 1


if __name__ == "__main__":
    sys.exit(main())
