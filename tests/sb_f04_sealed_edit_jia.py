"""sb_f04 · EVA-04 复现：封存后手改蒸发卤度点必须失败，正式点零改动。

口径选择：乙（勘误只进影子草案，正式点升正前零改动）。
本文件盯的是「蒸发卤度服务直接改正式点」这一路：封存后直改入口必须 409，
且蒸发采集正式卤度与封存快照卤度都保持零改动。
"""
from __future__ import annotations

from conftest import login_writer


def _seal_eva04(c) -> tuple[int, dict]:
    """复现 EVA-04：采集 → 封存，得到一条已封存的蒸发卤度点。"""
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


def test_eva04_post_seal_hand_edit_rejected_zero_change(client):
    c, store = client
    rid, seal = _seal_eva04(c)
    before_reading = store.fetch_one(
        "SELECT brix_value FROM sb_evap_reading WHERE id=?", (rid,)
    )["brix_value"]
    before_seal = store.fetch_one(
        "SELECT sealed_brix FROM sb_brine_seal WHERE id=?", (seal["id"],)
    )["sealed_brix"]

    resp = c.post(
        f"/api/evap/readings/{rid}/edit",
        json={"brix_value": 24.0, "reason": "封存后手改卤度点"},
    )
    assert resp.status_code == 409, resp.text
    assert resp.json()["detail"]["code"] == "SEALED_LOCKED"

    after_reading = store.fetch_one(
        "SELECT brix_value FROM sb_evap_reading WHERE id=?", (rid,)
    )["brix_value"]
    after_seal = store.fetch_one(
        "SELECT sealed_brix FROM sb_brine_seal WHERE id=?", (seal["id"],)
    )["sealed_brix"]
    assert after_reading == before_reading
    assert after_seal == before_seal

    audit = store.fetch_one(
        "SELECT * FROM sb_audit_trail WHERE action='evap_edit_rejected' ORDER BY id DESC LIMIT 1"
    )
    assert audit is not None
    assert audit["entity_id"] == rid


def test_unsealed_reading_direct_edit_still_processes(client):
    c, store = client
    login_writer(c)
    rid = store.execute(
        """
        INSERT INTO sb_evap_reading(
            pool_code, sampled_at, brix_value, surface_temp_c, humidity_pct,
            refract_source, operator_name, tide_ledger_id, humidity_source
        ) VALUES ('EVA-04B','2025-12-03T00:00:00Z',20.0,30.0,NULL,'manual','测试',NULL,'manual')
        """
    )
    resp = c.post(
        f"/api/evap/readings/{rid}/edit",
        json={"brix_value": 21.0, "reason": "未封存补录"},
    )
    assert resp.status_code == 200, resp.text
    assert store.fetch_one(
        "SELECT brix_value FROM sb_evap_reading WHERE id=?", (rid,)
    )["brix_value"] == 21.0
