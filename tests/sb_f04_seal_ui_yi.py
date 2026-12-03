"""sb_f04 · 乙口径：卤度封存页只读展示泥印/版次，勘误只能进影子草案。

盯的是「封存页可编辑假态」这一路：已封存的卤度点在页面上必须是只读展示，
不得出现可改正式点的输入控件；封存点栏须显示泥印与封存版次；
手改只能开影子草案（影子号 + 双人交叉见证），升正前正式点零改动。
"""
from __future__ import annotations

from conftest import login_writer


def _sealed_reading(c) -> tuple[int, dict]:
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


def test_seal_page_readonly_stamp_and_version_columns(client):
    c, _store = client
    login_writer(c)
    html = c.get("/seal").text
    assert "泥印" in html
    assert "版次" in html

    js = c.get("/assets/app.js").text
    assert "stamp_state" in js
    assert "seal_version" in js
    # 已封存行只读：不得渲染可改正式点的输入控件
    assert "data-edit-sealed" not in js
    assert 'data-draft-reading' in js


def test_seal_list_exposes_stamp_and_version(client):
    c, _store = client
    login_writer(c)
    items = c.get("/api/seal/list").json()["items"]
    assert items
    for item in items:
        assert "stamp_no" in item
        assert "stamp_state" in item
        assert "seal_version" in item


def test_correction_draft_needs_two_cross_witnesses_and_freezes_formal(client):
    c, store = client
    rid, _seal = _sealed_reading(c)
    before = store.fetch_one(
        "SELECT brix_value FROM sb_evap_reading WHERE id=?", (rid,)
    )["brix_value"]

    same = c.post(
        f"/api/evap/readings/{rid}/corrections",
        json={
            "proposed_brix": 21.0,
            "reason": "封存后勘误",
            "witness_a": "甲",
            "witness_b": "甲",
        },
    )
    assert same.status_code == 409, same.text
    assert same.json()["detail"]["code"] == "WITNESS_INVALID"

    missing = c.post(
        f"/api/evap/readings/{rid}/corrections",
        json={
            "proposed_brix": 21.0,
            "reason": "封存后勘误",
            "witness_a": "质检·周岚",
            "witness_b": "",
        },
    )
    assert missing.status_code == 409, missing.text
    assert missing.json()["detail"]["code"] == "WITNESS_INVALID"

    ok = c.post(
        f"/api/evap/readings/{rid}/corrections",
        json={
            "proposed_brix": 21.0,
            "reason": "封存后勘误",
            "witness_a": "质检·周岚",
            "witness_b": "仓管·陈渡",
        },
    )
    assert ok.status_code == 200, ok.text
    draft = ok.json()["item"]
    assert draft["status"] == "draft"
    assert draft["shadow_no"].startswith("SHADOW-")
    assert draft["base_brix"] == before

    # 升正前正式点零改动
    assert store.fetch_one(
        "SELECT brix_value FROM sb_evap_reading WHERE id=?", (rid,)
    )["brix_value"] == before


def test_ink_fell_blocks_correction_until_ink_replaced(client):
    c, store = client
    rid, seal = _sealed_reading(c)
    stamp_before = seal["stamp_no"]
    store.execute(
        "UPDATE sb_brine_seal SET stamp_state='detached' WHERE id=?", (seal["id"],)
    )

    blocked = c.post(
        f"/api/evap/readings/{rid}/corrections",
        json={
            "proposed_brix": 21.0,
            "reason": "封泥印脱落",
            "witness_a": "质检·周岚",
            "witness_b": "仓管·陈渡",
        },
    )
    assert blocked.status_code == 409, blocked.text
    assert blocked.json()["detail"]["code"] == "INK_MISMATCH"

    same_witness = c.post(
        f"/api/seal/{seal['id']}/ink-change",
        json={"witness_a": "甲", "witness_b": "甲", "note": "换印泥"},
    )
    assert same_witness.status_code == 409, same_witness.text
    assert same_witness.json()["detail"]["code"] == "WITNESS_INVALID"

    replaced = c.post(
        f"/api/seal/{seal['id']}/ink-change",
        json={"witness_a": "质检·周岚", "witness_b": "仓管·陈渡", "note": "换印泥"},
    )
    assert replaced.status_code == 200, replaced.text
    item = replaced.json()["item"]
    assert item["stamp_state"] == "intact"
    assert item["stamp_no"] != stamp_before
    # 换印泥不改封存版次与封存卤度
    assert item["version"] == seal["version"]
    assert item["sealed_brix"] == seal["sealed_brix"]

    ink = c.get("/api/seal/ink-changes").json()["items"]
    assert ink[0]["seal_id"] == seal["id"]
    assert ink[0]["old_stamp_no"] == stamp_before
    assert ink[0]["new_stamp_no"] == item["stamp_no"]
    assert ink[0]["witness_a"] == "质检·周岚"
    assert ink[0]["witness_b"] == "仓管·陈渡"

    retry = c.post(
        f"/api/evap/readings/{rid}/corrections",
        json={
            "proposed_brix": 21.0,
            "reason": "换印后勘误",
            "witness_a": "质检·周岚",
            "witness_b": "仓管·陈渡",
        },
    )
    assert retry.status_code == 200, retry.text
    assert retry.json()["item"]["base_seal_version"] == seal["version"]
