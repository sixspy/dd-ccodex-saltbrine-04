"""卤度快照封存。"""
from __future__ import annotations

import secrets
from typing import Any, Dict, List, Optional

from backend.identity import OperatorProfile
from backend.policy import BrinePolicy, PolicyViolation
from backend.bindings import StoreBindingMixin
from backend.store import SaltbrineStore


def _gen_seal_code() -> str:
    return "SEAL-" + secrets.token_hex(4).upper()


def _gen_stamp_no() -> str:
    return "STAMP-" + secrets.token_hex(4).upper()


class BrineSealFlow(StoreBindingMixin):
    def __init__(self, store: Optional[SaltbrineStore] = None, policy: Optional[BrinePolicy] = None) -> None:
        super().__init__(store)
        self._policy_override = policy

    @property
    def policy(self) -> BrinePolicy:
        if self._policy_override is not None:
            return self._policy_override
        return BrinePolicy(self.store)

    def list_seals(self, limit: int = 60) -> List[Dict[str, Any]]:
        return self.store.fetch_all(
            """
            SELECT s.*, s.version AS seal_version, e.pool_code, e.brix_value AS sampled_brix
            FROM sb_brine_seal s
            JOIN sb_evap_reading e ON e.id=s.evap_reading_id
            ORDER BY s.sealed_at DESC LIMIT ?
            """,
            (limit,),
        )

    def get_seal(self, seal_id: int) -> Optional[Dict[str, Any]]:
        return self.store.fetch_one(
            """
            SELECT s.*, s.version AS seal_version, e.pool_code, e.sampled_at
            FROM sb_brine_seal s
            JOIN sb_evap_reading e ON e.id=s.evap_reading_id
            WHERE s.id=?
            """,
            (seal_id,),
        )

    def seal_reading(self, actor: OperatorProfile, evap_reading_id: int, witness: str) -> Dict[str, Any]:
        evap = self.policy.assert_evap_exists(evap_reading_id)
        if not self.policy.can_seal_brix(evap["brix_value"]):
            raise PolicyViolation("BRIX_LOW", "卤度未达封存门槛，禁止封存快照")
        existing = self.store.fetch_one(
            """
            SELECT id FROM sb_brine_seal
            WHERE evap_reading_id=? AND status='sealed'
            """,
            (evap_reading_id,),
        )
        if existing:
            raise PolicyViolation("SEAL_EXISTS", "该采集记录已有封存快照")
        code = _gen_seal_code()
        sealed_at = self.store.now_iso()
        sid = self.store.execute(
            """
            INSERT INTO sb_brine_seal(
                seal_code, evap_reading_id, sealed_at, sealed_brix, witness, status,
                stamp_no, stamp_state, version
            ) VALUES (?,?,?,?,?, 'sealed', ?, 'intact', 1)
            """,
            (
                code,
                evap_reading_id,
                sealed_at,
                evap["brix_value"],
                witness or actor.display_name,
                _gen_stamp_no(),
            ),
        )
        self.store.audit(
            "brine_seal",
            "brine_seal",
            sid,
            actor.username,
            {"seal_code": code, "brix": evap["brix_value"]},
        )
        return self.get_seal(sid) or {}

    def replace_ink(
        self,
        actor: OperatorProfile,
        seal_id: int,
        witness_a: str,
        witness_b: str,
        note: str = "",
    ) -> Dict[str, Any]:
        """稽查短访发现封泥印脱落：先换印泥，再核对封存版次。

        换印泥本身不改封存卤度与版次，只把泥印号换成新印并留下换印泥纪录，
        须双人交叉见证，且印泥纪录与封存版次对齐。
        """
        seal = self.get_seal(seal_id)
        if not seal:
            raise PolicyViolation("SEAL_MISSING", "快照不存在")
        if seal["status"] != "sealed":
            raise PolicyViolation("SEAL_VOID", "快照已作废")
        wa = (witness_a or "").strip()
        wb = (witness_b or "").strip()
        if not wa or not wb or wa == wb:
            raise PolicyViolation("WITNESS_INVALID", "换印泥须由两位不同见证人交叉见证")
        new_stamp = _gen_stamp_no()
        record_no = "INK-" + secrets.token_hex(4).upper()
        changed_at = self.store.now_iso()
        with self.store.transaction() as conn:
            conn.execute(
                """
                UPDATE sb_brine_seal
                SET stamp_no=?, stamp_state='intact'
                WHERE id=?
                """,
                (new_stamp, seal_id),
            )
            conn.execute(
                """
                INSERT INTO sb_ink_change(
                    seal_id, record_no, old_stamp_no, new_stamp_no, changed_by,
                    witness_a, witness_b, changed_at
                ) VALUES (?,?,?,?,?,?,?,?)
                """,
                (
                    seal_id,
                    record_no,
                    seal["stamp_no"],
                    new_stamp,
                    actor.username,
                    wa,
                    wb,
                    changed_at,
                ),
            )
        self.store.audit(
            "seal_ink_change",
            "brine_seal",
            seal_id,
            actor.username,
            {
                "record_no": record_no,
                "old_stamp_no": seal["stamp_no"],
                "new_stamp_no": new_stamp,
                "seal_version": seal["version"],
                "note": note,
                "witness_a": wa,
                "witness_b": wb,
            },
        )
        return self.get_seal(seal_id) or {}

    def list_ink_changes(self, limit: int = 40) -> List[Dict[str, Any]]:
        return self.store.fetch_all(
            "SELECT * FROM sb_ink_change ORDER BY id DESC LIMIT ?",
            (limit,),
        )

    def void_seal(self, actor: OperatorProfile, seal_id: int, reason: str) -> Dict[str, Any]:
        seal = self.get_seal(seal_id)
        if not seal:
            raise PolicyViolation("SEAL_MISSING", "快照不存在")
        if seal["status"] != "sealed":
            raise PolicyViolation("SEAL_VOID", "快照已作废")
        grade = self.store.fetch_one(
            "SELECT id FROM sb_crystal_grade WHERE brine_seal_id=? AND voided=0",
            (seal_id,),
        )
        if grade:
            raise PolicyViolation("SEAL_HAS_GRADE", "已关联分级证，禁止作废封存")
        self.store.execute(
            "UPDATE sb_brine_seal SET status='void' WHERE id=?",
            (seal_id,),
        )
        self.store.audit(
            "void_seal",
            "brine_seal",
            seal_id,
            actor.username,
            {"reason": reason},
        )
        return self.get_seal(seal_id) or {}