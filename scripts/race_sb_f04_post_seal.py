"""sb_f04 争用对打脚本：并发双请求升正同一封存卤度点。

用法：
    python scripts/race_sb_f04_post_seal.py

脚本在临时库上起一个真实 uvicorn 服务，用两个并发 HTTP 请求同时升正
两条影子勘误草案，断言只许一路成功；失败态是「两路皆改」。
"""
from __future__ import annotations

import os
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path

import httpx
import uvicorn

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.store import SaltbrineStore, set_store  # noqa: E402


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _boot(tmp_db: str) -> tuple[threading.Thread, uvicorn.Server]:
    os.environ["SALTBRINE_DB"] = tmp_db
    store = SaltbrineStore(tmp_db)
    store.load_seed_file(ROOT / "fixtures" / "seed.json")
    set_store(store)

    import app as app_module  # noqa: E402  (env must be set first)

    port = _free_port()
    config = uvicorn.Config(app_module.app, host="127.0.0.1", port=port, log_level="error")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    return thread, port


def main() -> int:
    tmp = tempfile.mkdtemp(prefix="sb_f04_race_")
    tmp_db = str(Path(tmp) / "race.db")
    thread, port = _boot(tmp_db)
    base = f"http://127.0.0.1:{port}"
    try:
        with httpx.Client(base_url=base, timeout=10.0) as c:
            token = c.post(
                "/api/auth/login",
                json={"username": "salter", "password": "brine-demo"},
            ).json()["token"]
            h = {"X-Saltbrine-Token": token}

            evap = c.post(
                "/api/evap/readings/manual",
                headers=h,
                json={"pool_code": "EVA-04", "brix_value": 20.5, "surface_temp_c": 31.0},
            )
            rid = evap.json()["item"]["id"]
            seal = c.post("/api/seal/create", headers=h, json={"evap_reading_id": rid, "witness": "质检·周岚"})
            seal_id = seal.json()["item"]["id"]

            drafts = []
            for brix in (21.0, 22.0):
                r = c.post(
                    f"/api/evap/readings/{rid}/corrections",
                    headers=h,
                    json={
                        "proposed_brix": brix,
                        "reason": "竞态勘误",
                        "witness_a": "质检·周岚",
                        "witness_b": "仓管·陈渡",
                    },
                )
                drafts.append(r.json()["item"]["id"])

            barrier = threading.Barrier(2)
            results: dict[int, tuple[int, dict]] = {}

            def hit(draft_id: int) -> None:
                with httpx.Client(base_url=base, timeout=10.0) as cc:
                    barrier.wait()
                    r = cc.post(f"/api/evap/corrections/{draft_id}/promote", headers=h)
                    results[draft_id] = (r.status_code, r.json())

            threads = [threading.Thread(target=hit, args=(d,)) for d in drafts]
            for t in threads:
                t.start()
            for t in threads:
                t.join()

            ok = [d for d, (code, _) in results.items() if code == 200]
            rejected = [d for d, (code, _) in results.items() if code != 200]
            print("升正结果：", results)
            if len(ok) != 1:
                print(f"FAIL：两路皆改或皆败，ok={ok} rejected={rejected}")
                return 1

            final = c.get(f"/api/evap/readings?pool_code=EVA-04", headers=h)
            reading_brix = next(
                i["brix_value"] for i in final.json()["items"] if i["id"] == rid
            )
            seals = c.get("/api/seal/list", headers=h).json()["items"]
            winner_brix = next(s["sealed_brix"] for s in seals if s["id"] == seal_id)
            if abs(reading_brix - winner_brix) > 1e-9:
                print(f"FAIL：正式点 {reading_brix} 与封存卤度 {winner_brix} 不一致")
                return 1
            print(f"PASS：仅一路升正，正式点={reading_brix}，封存版次一致")
            return 0
    finally:
        thread.join(timeout=0)


if __name__ == "__main__":
    raise SystemExit(main())
