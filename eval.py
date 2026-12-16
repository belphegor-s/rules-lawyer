import json
import sys
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8765"
PAUSE = 15

collection = Path(__file__).parent / "postman" / "rules-lawyer.postman_collection.json"
items = json.loads(collection.read_text(encoding="utf-8"))["item"]
run = time.strftime("%m%d-%H%M")
sys.stdout.reconfigure(encoding="utf-8")


def ask(body: dict) -> tuple[int, str]:
    req = Request(f"{BASE}/ask", json.dumps(body).encode(), {"Content-Type": "application/json"})
    try:
        with urlopen(req, timeout=120) as res:
            return res.status, json.load(res)["answer"]
    except HTTPError as e:
        return e.code, e.read().decode()


print(f"run {run}")
for item in items:
    body = json.loads(item["request"]["body"]["raw"])
    body["conversation_id"] = f"{body['conversation_id']}-{run}"

    start = time.time()
    status, answer = ask(body)
    print(f"{item['name']:<30} {status} {time.time() - start:5.1f}s  {answer[:90]!r}")

    time.sleep(PAUSE)
