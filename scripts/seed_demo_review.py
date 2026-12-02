"""CI / 演示环境：登录后上传示例文档并发起一次审查，等结论落库，输出审查 ID。

用法：
    python scripts/seed_demo_review.py --api http://127.0.0.1:8000 \
        --email ci@idca.local --password 'Ci#12345678'

输出最后一行固定为 `REVIEW_ID=<uuid>`，便于 CI 写入 GITHUB_ENV。
"""

import argparse
import sys
import time

import httpx

POLICY = """一、我们收集的信息
我们会收集您的姓名与手机号，并与第三方共享。

二、其他
本政策自发布之日起生效。
""".encode()


def main() -> int:
    parser = argparse.ArgumentParser(description="上传示例文档并发起一次审查")
    parser.add_argument("--api", default="http://127.0.0.1:8000")
    parser.add_argument("--email", required=True)
    parser.add_argument("--password", required=True)
    parser.add_argument("--timeout", type=int, default=120)
    args = parser.parse_args()

    with httpx.Client(base_url=args.api, timeout=30.0) as client:
        login = client.post(
            "/api/v1/auth/login",
            json={"email": args.email, "password": args.password},
        )
        login.raise_for_status()
        token = login.json()["data"]["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        uploaded = client.post(
            "/api/v1/documents",
            files={"file": ("ci-sample.txt", POLICY, "text/plain")},
            data={"scope": "full"},
            headers=headers,
        )
        uploaded.raise_for_status()
        document_id = uploaded.json()["data"]["id"]

        created = client.post(
            "/api/v1/reviews", json={"document_id": document_id}, headers=headers
        )
        created.raise_for_status()
        review_id = created.json()["data"]["id"]

        deadline = time.monotonic() + args.timeout
        status = "running"
        while time.monotonic() < deadline:
            detail = client.get(f"/api/v1/reviews/{review_id}", headers=headers)
            detail.raise_for_status()
            status = detail.json()["data"]["status"]
            if status in {"completed", "failed"}:
                break
            time.sleep(1.0)
        if status != "completed":
            print(f"审查未完成：status={status}", file=sys.stderr)
            return 1

    print(f"REVIEW_ID={review_id}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
