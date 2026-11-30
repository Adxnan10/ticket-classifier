"""Load data/sample_tickets.json into the running service via POST /tickets."""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import httpx

SAMPLE_FILE = Path(__file__).resolve().parent.parent / "data" / "sample_tickets.json"
DEFAULT_BASE_URL = "http://127.0.0.1:8000"


def main() -> None:
    base_url = sys.argv[1].rstrip("/") if len(sys.argv) > 1 else DEFAULT_BASE_URL
    tickets = json.loads(SAMPLE_FILE.read_text(encoding="utf-8"))

    with httpx.Client(base_url=base_url, timeout=10.0) as client:
        for ticket in tickets:
            resp = client.post("/tickets", json=ticket)
            label = "queued" if resp.status_code == 202 else f"skipped ({resp.status_code})"
            print(f"{ticket['id']}: {label}")

        # Poll briefly so the caller can see classified results right away.
        for _ in range(30):
            items = client.get("/tickets", params={"limit": 100}).json()["items"]
            if all(item["status"] in ("classified", "failed") for item in items):
                break
            time.sleep(0.2)

        print("\nCurrent tickets:")
        for item in sorted(items, key=lambda t: t["id"]):
            print(
                f"  {item['id']} | {item['status']:10s} | "
                f"{str(item['category'] or '-'):9s} | "
                f"{str(item['priority'] or '-'):6s} | {item['summary'] or item['last_error'] or ''}"
            )


if __name__ == "__main__":
    main()
