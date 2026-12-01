"""遗物登记领域服务。

在通用卡片骨架之外承担重编号勘正的领域规则：

- 每件遗物在登记时取得稳定的「器物身份」，勘正只改业务编号，身份永不改变；
- 同号多卡（历史撞号）被显式标记为编号冲突，新编号必须只对应一件可流通遗物；
- 勘正沿革持久化到独立台账，卡片保留改正前的确切记录（含出土层位）可回查；
- 勘正未决期间的请求一律落成「搁置申请」，不会用最近一次登记悄悄覆盖旧依据；
- 入库核验按编号须唯一解析，按器物身份随时可验，独立实体不会被同号问题卡住。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.services.base import BaseModuleService
from app.store import store

CORRECTION_LEDGER = "renumber_corrections"
HOLD_LEDGER = "held_requests"
CORRECTING_STATUS = "勘正中"
LEGACY_MARK = "历史旧卡"


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


class ArtifactRegisterService(BaseModuleService):
    MODULE = "artifact_register"
    ENTITY = "遗物档案"
    OPERATION_TERM = "确认遗物"
    ACTION_HOLD = None
    LIST_FIELDS = ["遗物编号", "出土地点", "出土层位", "遗物类型", "器物名称", "完整程度", "登记人", "备注说明"]
    REQUIRED_FIELDS = ["遗物编号", "出土地点", "出土层位"]
    STATUS_ORDER = ["待登记", "已登记", "已清洗", "已入库", CORRECTING_STATUS]
    ACTION_RULES = {"确认遗物": "已登记", "清洗登记": "已清洗", "入库归档": "已入库"}
    NEGATIVE_ACTIONS = []

    # ---- 通用查询辅助 -------------------------------------------------------
    def cards_by_number(self, number: str) -> list[dict[str, Any]]:
        return [
            row for row in store.rows(self.MODULE)
            if str(row.get("遗物编号", "")).strip() == str(number).strip()
        ]

    def card_by_identity(self, identity: str) -> dict[str, Any] | None:
        return next(
            (row for row in store.rows(self.MODULE)
             if row.get("器物身份") == identity),
            None,
        )

    @staticmethod
    def is_correcting(row: dict[str, Any]) -> bool:
        return row.get("勘正状态") == "进行中" or row.get("status") == CORRECTING_STATUS

    @staticmethod
    def _next_identity(rows: list[dict[str, Any]]) -> str:
        used = [
            int(str(row.get("器物身份", "")).removeprefix("ART-"))
            for row in rows
            if str(row.get("器物身份", "")).startswith("ART-")
        ]
        return f"ART-{max(used, default=0) + 1:04d}"

    @staticmethod
    def _history_entry(row: dict[str, Any], note: str) -> dict[str, Any]:
        return {
            "编号": row.get("遗物编号"),
            "出土地点": row.get("出土地点"),
            "出土层位": row.get("出土层位"),
            "遗物类型": row.get("遗物类型"),
            "器物名称": row.get("器物名称"),
            "记录时间": now_iso(),
            "说明": note,
        }

    # ---- 登记：普通登记查重，历史旧卡走 legacy 通道保留撞号事实 --------------
    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        missing = [
            field for field in self.REQUIRED_FIELDS
            if not str(values.get(field) or "").strip()
        ]
        if missing:
            return None, missing

        rows = store.rows(self.MODULE)
        number = str(values["遗物编号"]).strip()
        legacy = bool(values.get("legacy"))
        same_number = self.cards_by_number(number)

        if not legacy:
            # 新登记只允许一个编号对应一件可流通遗物。
            # 若该编号正在勘正，请求被搁置留痕，而不是退回后由后续登记覆盖旧依据。
            if same_number:
                if any(self.is_correcting(row) for row in same_number):
                    hold = self._record_hold(
                        kind="遗物登记",
                        request_number=number,
                        reason="编号正在重编号勘正，登记请求搁置待勘正完成后处理",
                        payload=dict(values),
                    )
                    raise HeldRequestError(
                        f"编号 {number} 正在重编号勘正，登记请求已搁置（{hold['id']}），勘正完成前不得覆盖旧依据"
                    )
                raise ConflictError(f"遗物编号 {number} 已被占用，新编号只能对应一件可流通遗物")

        entry: dict[str, Any] = {"id": max((int(row.get("id", 0)) for row in rows), default=0) + 1}
        entry.update({field: values.get(field) for field in self.LIST_FIELDS})
        entry["遗物编号"] = number
        entry["器物身份"] = values.get("器物身份") or self._next_identity(rows)
        entry["重编号沿革"] = [self._history_entry(entry, "初次登记编号")]
        entry["入库凭据"] = []
        entry["相关勘正"] = []
        entry["编号冲突"] = bool(same_number)
        entry["旧卡来源"] = LEGACY_MARK if legacy else None
        entry["勘正状态"] = None
        entry["status"] = self.STATUS_ORDER[0]
        entry["pending"] = True
        entry["abnormal"] = entry["编号冲突"]
        if entry["编号冲突"]:
            for row in same_number:
                row["编号冲突"] = True
                row["abnormal"] = True
        rows.append(entry)
        return entry, []

    # ---- 普通动作：勘正中的卡片冻结，不能借动作改写依据 ----------------------
    def _run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if self.is_correcting(entry):
            return None, f"器物身份 {entry.get('器物身份')} 正在重编号勘正，状态动作已冻结，待勘正完成后办理"
        return super()._run_action(entry_id, action)

    # ---- 入库核验 -----------------------------------------------------------
    def verify_intake(
        self,
        *,
        artifact_number: str | None = None,
        artifact_identity: str | None = None,
        operator: str | None = None,
    ) -> dict[str, Any]:
        """核验一件可流通遗物并签发入库凭据。

        凭器物身份：实体独立，任何时候都能核验，不会被同号冲突卡住；
        凭器物编号：必须唯一解析到一件卡片；撞号未决或勘正中则搁置留痕。
        """
        operator = str(operator or "仓管员").strip() or "仓管员"
        rows = store.rows(self.MODULE)

        if artifact_identity:
            card = self.card_by_identity(str(artifact_identity).strip())
            if card is None:
                raise LookupError(f"器物身份 {artifact_identity} 查无对应遗物")
        elif artifact_number:
            matches = self.cards_by_number(str(artifact_number).strip())
            if not matches:
                raise LookupError(f"遗物编号 {artifact_number} 查无对应遗物")
            if any(self.is_correcting(row) for row in matches):
                hold = self._record_hold(
                    kind="入库核验",
                    request_number=str(artifact_number).strip(),
                    reason="编号正在重编号勘正，入库核验搁置，待编号唯一后重试",
                    payload={"operator": operator},
                )
                raise HeldRequestError(
                    f"编号 {artifact_number} 正在勘正，入库核验已搁置（{hold['id']}），可改用器物身份核验独立实体"
                )
            if len(matches) > 1:
                identities = sorted(row.get("器物身份") for row in matches)
                hold = self._record_hold(
                    kind="入库核验",
                    request_number=str(artifact_number).strip(),
                    reason=f"编号对应 {len(matches)} 件遗物 {identities}，归属不明，搁置待重编号勘正",
                    payload={"operator": operator},
                )
                raise HeldRequestError(
                    f"编号 {artifact_number} 同时对应 {len(matches)} 件遗物，入库核验已搁置（{hold['id']}），请凭器物身份核验"
                )
            card = matches[0]
        else:
            raise ValueError("必须提供遗物编号或器物身份之一发起核验")

        if card.get("status") == "已入库":
            return {
                "ok": True,
                "message": "该遗物已入库，未重复签发凭据",
                "artifact_identity": card.get("器物身份"),
                "artifact_number": card.get("遗物编号"),
                "credentials": list(card.get("入库凭据", [])),
                "credential_count": len(card.get("入库凭据", [])),
            }

        credential = {
            "凭据号": f"CRED-{card['id']:04d}-{len(card.get('入库凭据', [])) + 1:02d}",
            "核验编号": card.get("遗物编号"),
            "器物身份": card.get("器物身份"),
            "核验人": operator,
            "核验时间": now_iso(),
        }
        card.setdefault("入库凭据", []).append(credential)
        card["status"] = "已入库"
        card["pending"] = False
        # 核验成功后释放本实体此前挂起的同编号申请。
        self._release_holds_for(card)
        return {
            "ok": True,
            "message": "入库核验通过，凭据已签发",
            "artifact_identity": card.get("器物身份"),
            "artifact_number": card.get("遗物编号"),
            "credentials": list(card["入库凭据"]),
            "credential_count": len(card["入库凭据"]),
        }

    # ---- 重编号勘正 ---------------------------------------------------------
    def open_correction(
        self,
        *,
        old_number: str,
        artifact_identity: str,
        new_number: str,
        reason: str | None = None,
        operator: str | None = None,
    ) -> dict[str, Any]:
        old_number = str(old_number).strip()
        new_number = str(new_number).strip()
        artifact_identity = str(artifact_identity).strip()
        if not old_number or not new_number or not artifact_identity:
            raise ValueError("旧编号、新编号和器物身份均为必填")
        if old_number == new_number:
            raise ConflictError("新编号必须与旧编号不同")

        shared = self.cards_by_number(old_number)
        if not shared:
            raise LookupError(f"旧编号 {old_number} 查无遗物卡片")
        target = self.card_by_identity(artifact_identity)
        if target is None:
            raise LookupError(f"器物身份 {artifact_identity} 查无对应遗物")
        if target.get("遗物编号") != old_number:
            raise ValueError(
                f"器物身份 {artifact_identity} 当前编号为 {target.get('遗物编号')}，与旧编号 {old_number} 不符"
            )
        if self.is_correcting(target):
            raise ConflictError(f"器物身份 {artifact_identity} 已存在进行中的勘正")
        # 新编号只能对应一件可流通遗物，且不得与任何在用编号撞号。
        if self.cards_by_number(new_number):
            raise ConflictError(f"新编号 {new_number} 已被占用，无法保证唯一对应一件可流通遗物")

        corrections = store.ledger_get(CORRECTION_LEDGER)
        next_seq = max(
            (int(item["id"].removeprefix("CORR-")) for item in corrections
             if item.get("id", "").startswith("CORR-")),
            default=0,
        ) + 1
        correction_id = f"CORR-{next_seq:04d}"
        snapshot = {
            field: target.get(field)
            for field in ["遗物编号", "出土地点", "出土层位", "遗物类型", "器物名称", "完整程度", "登记人"]
        }
        correction = {
            "id": correction_id,
            "status": "进行中",
            "旧编号": old_number,
            "新编号": new_number,
            "器物身份": artifact_identity,
            "卡片id": target["id"],
            "同号卡片": [
                {"卡片id": row["id"], "器物身份": row.get("器物身份"), "遗物类型": row.get("遗物类型")}
                for row in shared
            ],
            "改正前记录": snapshot,
            "勘正事由": reason or "消解旧编号撞号",
            "发起人": operator or "登记岗",
            "发起时间": now_iso(),
            "完成时间": None,
        }
        corrections.append(correction)
        store.ledger_put(CORRECTION_LEDGER, corrections)

        # 同号卡片全部进入勘正冻结：未完成勘正前谁都不能改写这些旧依据。
        for row in shared:
            row["勘正状态"] = "进行中"
            row["status"] = CORRECTING_STATUS
            row["pending"] = True
            row.setdefault("相关勘正", []).append(correction_id)
        return correction

    def complete_correction(self, correction_id: str, *, operator: str | None = None) -> dict[str, Any]:
        corrections = store.ledger_get(CORRECTION_LEDGER)
        correction = next((item for item in corrections if item["id"] == correction_id), None)
        if correction is None:
            raise LookupError(f"勘正单 {correction_id} 不存在")
        if correction["status"] != "进行中":
            raise ConflictError(f"勘正单 {correction_id} 已{correction['status']}，不能重复办结")

        target = self.card_by_identity(correction["器物身份"])
        if target is None:
            raise LookupError("勘正目标遗物已不存在")
        new_number = correction["新编号"]
        # 办结前再次校验新编号仍然唯一。
        if any(row.get("遗物编号") == new_number and row.get("器物身份") != target.get("器物身份")
               for row in store.rows(self.MODULE)):
            raise ConflictError(f"新编号 {new_number} 已被其他遗物占用，勘正不能办结")

        old_number = correction["旧编号"]
        target.setdefault("重编号沿革", []).append(
            self._history_entry(target, f"重编号勘正 {correction_id}：{old_number} → {new_number}")
        )
        target["遗物编号"] = new_number
        target["勘正状态"] = "已完成"
        target["status"] = "已登记"
        target["pending"] = False
        target["相关勘正"] = [
            cid for cid in target.get("相关勘正", []) if cid != correction_id
        ]

        # 其余同号旧卡解除冻结；若该旧编号已只剩一张卡，则撞号事实消解。
        for row in self.cards_by_number(old_number):
            if row.get("器物身份") == target.get("器物身份"):
                continue
            row["勘正状态"] = None
            row["相关勘正"] = [
                cid for cid in row.get("相关勘正", []) if cid != correction_id
            ]
            row["status"] = row.get("status") if row.get("status") != CORRECTING_STATUS else "已登记"
            row["pending"] = row.get("status") not in ("已确认", "已入库")
        if len(self.cards_by_number(old_number)) <= 1:
            for row in self.cards_by_number(old_number):
                row["编号冲突"] = False
                row["abnormal"] = False

        correction["status"] = "已完成"
        correction["完成时间"] = now_iso()
        correction["办结人"] = operator or "登记岗"
        store.ledger_put(CORRECTION_LEDGER, corrections)

        # 陶器类型稿按器物身份跟随改号，定类结论不串到其他同号实体。
        ceramic_rows = store.rows("ceramic_typology")
        ceramic_changed = False
        for draft in ceramic_rows:
            if draft.get("关联器物身份") != target.get("器物身份"):
                continue
            draft.setdefault("编号沿革", []).append(
                {"旧器物编号": old_number, "新器物编号": new_number,
                 "时间": now_iso(), "依据": correction_id}
            )
            draft["器物编号"] = new_number
            draft["搁置状态"] = None
            ceramic_changed = True
        if ceramic_changed:
            store.persist_foreign_module("ceramic_typology", ceramic_rows)

        self._release_number_holds(old_number, correction_id)
        return correction

    def cancel_correction(self, correction_id: str, *, reason: str | None = None) -> dict[str, Any]:
        corrections = store.ledger_get(CORRECTION_LEDGER)
        correction = next((item for item in corrections if item["id"] == correction_id), None)
        if correction is None:
            raise LookupError(f"勘正单 {correction_id} 不存在")
        if correction["status"] != "进行中":
            raise ConflictError(f"勘正单 {correction_id} 已{correction['status']}，不能撤销")

        old_number = correction["旧编号"]
        for row in self.cards_by_number(old_number):
            if correction_id in row.get("相关勘正", []):
                row["勘正状态"] = None
                row["相关勘正"] = [
                    cid for cid in row.get("相关勘正", []) if cid != correction_id
                ]
                row["status"] = "已登记"
                row["pending"] = False
        correction["status"] = "已撤销"
        correction["完成时间"] = now_iso()
        correction["撤销原因"] = reason or "未给出原因"
        store.ledger_put(CORRECTION_LEDGER, corrections)

        # 冻结解除后，该编号下因本次勘正搁置的申请回到可办理状态（原稿/原申请保留）。
        holds = store.ledger_get(HOLD_LEDGER)
        hold_changed = False
        for hold in holds:
            if hold["status"] == "搁置中" and hold["request_number"] == old_number:
                hold["status"] = "可重试"
                hold["resolved_at"] = now_iso()
                hold["resolution"] = f"勘正 {correction_id} 已撤销，冻结解除，可按原稿/原申请办理"
                hold_changed = True
        if hold_changed:
            store.ledger_put(HOLD_LEDGER, holds)
        return correction

    def list_corrections(self) -> list[dict[str, Any]]:
        return store.ledger_get(CORRECTION_LEDGER)

    def correction_history(self, entry_id: int) -> dict[str, Any]:
        card = store.find(self.MODULE, entry_id)
        if card is None:
            raise LookupError(f"遗物档案 {entry_id} 不存在")
        corrections = [
            item for item in store.ledger_get(CORRECTION_LEDGER)
            if item.get("器物身份") == card.get("器物身份")
        ]
        return {
            "artifact_identity": card.get("器物身份"),
            "current_number": card.get("遗物编号"),
            "card_history": card.get("重编号沿革", []),
            "corrections": corrections,
        }

    # ---- 搁置申请台账 -------------------------------------------------------
    def _record_hold(
        self, *, kind: str, request_number: str, reason: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        holds = store.ledger_get(HOLD_LEDGER)
        # 以已持久化台账的最大序号发号，即使外层事务回滚也不会产生重复 ID。
        next_seq = max(
            (int(item["id"].removeprefix("HOLD-")) for item in holds if item.get("id", "").startswith("HOLD-")),
            default=0,
        ) + 1
        hold = {
            "id": f"HOLD-{next_seq:04d}",
            "kind": kind,
            "request_number": request_number,
            "reason": reason,
            "payload": payload,
            "status": "搁置中",
            "created_at": now_iso(),
            "resolved_at": None,
            "resolution": None,
        }
        holds.append(hold)
        store.ledger_put(HOLD_LEDGER, holds)
        return hold

    def list_holds(self) -> list[dict[str, Any]]:
        return store.ledger_get(HOLD_LEDGER)

    def record_external_hold(
        self, *, kind: str, request_number: str, reason: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        """供其他模块（如陶器类型学）登记跨模块搁置申请，统一进搁置台账。"""
        return self._record_hold(
            kind=kind, request_number=request_number, reason=reason, payload=payload
        )

    def retry_hold(self, hold_id: str) -> dict[str, Any]:
        holds = store.ledger_get(HOLD_LEDGER)
        hold = next((item for item in holds if item["id"] == hold_id), None)
        if hold is None:
            raise LookupError(f"搁置申请 {hold_id} 不存在")
        if hold["status"] != "搁置中":
            raise ConflictError(f"搁置申请 {hold_id} 已{hold['status']}")
        if any(self.is_correcting(row) for row in self.cards_by_number(hold["request_number"])):
            raise HeldRequestError(
                f"编号 {hold['request_number']} 的勘正尚未完成，搁置申请 {hold_id} 仍需等待"
            )
        hold["status"] = "可重试"
        hold["resolved_at"] = now_iso()
        hold["resolution"] = "编号已唯一，可按原申请重新办理"
        store.ledger_put(HOLD_LEDGER, holds)
        return hold

    def _release_number_holds(self, number: str, correction_id: str) -> None:
        holds = store.ledger_get(HOLD_LEDGER)
        changed = False
        for hold in holds:
            if hold["status"] == "搁置中" and hold["request_number"] == number:
                hold["status"] = "可重试"
                hold["resolved_at"] = now_iso()
                hold["resolution"] = f"勘正 {correction_id} 办结，编号归属已确定，可按原稿/原申请重试"
                changed = True
        if changed:
            store.ledger_put(HOLD_LEDGER, holds)

    def _release_holds_for(self, card: dict[str, Any]) -> None:
        number = card.get("遗物编号")
        holds = store.ledger_get(HOLD_LEDGER)
        changed = False
        for hold in holds:
            if hold["status"] == "搁置中" and hold["request_number"] == number:
                hold["status"] = "已随核验释放"
                hold["resolved_at"] = now_iso()
                hold["resolution"] = f"器物身份 {card.get('器物身份')} 已通过入库核验"
                changed = True
        if changed:
            store.ledger_put(HOLD_LEDGER, holds)


class ConflictError(ValueError):
    """业务编号冲突或状态不允许操作。"""


class HeldRequestError(RuntimeError):
    """请求未被拒绝也未被覆盖，而是持久化为搁置申请。"""
