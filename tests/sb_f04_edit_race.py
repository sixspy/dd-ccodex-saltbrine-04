"""sb_f04 · 改点互斥：同一封存卤度点的两路并发升正只许一路成。

失败态是「两路皆改」：两个影子草案同时原子升正，正式卤度点被改两次。
修复后两路互斥，只有一路 200，另一路 409；正式点只等于赢家提案。
"""
from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor

from conftest import login_writer
from backend.identity import OperatorProfile
from backend.policy import PolicyViolation


def _sealed_eva04(c) -> tuple[int, dict]:
    login_writer(c)
    evap = c.post(
        "/api/evap/readings/manual",
        json={
            "pool_code": "EVA-04",
            "brix_value": 20.5,
            "surface_temp_c": 31.0,
            "humidity_pct": None,
            "tide_ledger_id": None,
        },
    )
    assert evap.status_code == 200, evap.text
    rid = evap.json()["item"]["id"]
    seal = c.post("/api/seal/create", json={"evap_reading_id": rid, "witness": "质检·周岚"})
    assert seal.status_code == 200, seal.text
    return rid, seal.json()["item"]


def _draft(c, rid: int, proposed: float) -> int:
    resp = c.post(
        f"/api/evap/readings/{rid}/corrections",
        json={
            "proposed_brix": proposed,
            "reason": "竞态勘误",
            "witness_a": "质检·周岚",
            "witness_b": "仓管·陈渡",
        },
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["item"]["id"]


def test_two_concurrent_promotions_leave_one_winner(client):
    c, store = client
    rid, seal = _sealed_eva04(c)
    d1 = _draft(c, rid, 21.0)
    d2 = _draft(c, rid, 22.0)

    from app import correction_flow

    actor = OperatorProfile(
        id=1, username="salter", role="writer", display_name="晒盐员·韩潮"
    )
    barrier = threading.Barrier(2)

    def _promote(draft_id: int):
        barrier.wait()
        try:
            return ("ok", correction_flow.promote(actor, draft_id))
        except PolicyViolation as exc:
            return ("err", exc.code)

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = {d1: pool.submit(_promote, d1), d2: pool.submit(_promote, d2)}
        results = {did: fut.result() for did, fut in futures.items()}

    winners = [did for did, res in results.items() if res[0] == "ok"]
    losers = [res for res in results.values() if res[0] == "err"]
    assert len(winners) == 1, results
    assert len(losers) == 1
    assert losers[0][1] in {"MUTEX_BUSY", "CORRECTION_BASE_MOVED"}

    promoted = store.fetch_one(
        "SELECT * FROM sb_evap_correction WHERE status='promoted' ORDER BY id DESC LIMIT 1"
    )
    assert promoted is not None
    assert promoted["id"] == winners[0]

    final = store.fetch_one(
        "SELECT brix_value FROM sb_evap_reading WHERE id=?", (rid,)
    )["brix_value"]
    assert abs(final - promoted["proposed_brix"]) < 1e-9

    seal_row = store.fetch_one("SELECT version FROM sb_brine_seal WHERE id=?", (seal["id"],))
    assert seal_row["version"] == 2
