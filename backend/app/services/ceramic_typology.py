"""陶器类型学领域服务。

类型稿必须凭稳定的「器物身份」认领到核定的器物实例，而不是只凭会变动的器物编号：

- 登记稿件时关联器物身份，并解析当前编号；编号撞号时必须显式指定身份，拒绝猜测；
- 关联遗物进入重编号勘正后，稿件动作被搁置并保留原稿，状态不被悄悄推进或覆盖；
- 勘正办结后稿件按身份自动跟随新编号，原器型/分期结论只属于原实体，
  绝不会因为同号而流到另一件遗物（如铜镜结论串到残片）。
"""
from __future__ import annotations

from typing import Any

from app.services.artifact_register import ArtifactRegisterService, HeldRequestError, now_iso
from app.services.base import BaseModuleService
from app.store import store


class CeramicTypologyService(BaseModuleService):
    MODULE = "ceramic_typology"
    ENTITY = "类型记录"
    OPERATION_TERM = "确认分期"
    ACTION_HOLD = None
    LIST_FIELDS = ["器物编号", "器型类型", "纹饰描述", "胎质描述", "制作工艺", "分期断代", "鉴定人", "备注说明"]
    REQUIRED_FIELDS = ["器物编号", "器型类型", "纹饰描述"]
    STATUS_ORDER = ["待鉴定", "已鉴定", "已分期", "已发表"]
    ACTION_RULES = {"确认分期": "已鉴定", "提交复核": "已分期", "发表成果": "已发表"}
    NEGATIVE_ACTIONS = []

    def _resolve_artifact(
        self, number: str, identity: str | None
    ) -> dict[str, Any]:
        artifact_service: ArtifactRegisterService = self._artifact_service()
        if identity:
            card = artifact_service.card_by_identity(str(identity).strip())
            if card is None:
                raise LookupError(f"器物身份 {identity} 查无对应遗物，类型稿无法认领器物实例")
            if number and card.get("遗物编号") != str(number).strip():
                raise ValueError(
                    f"器物身份 {identity} 的当前编号为 {card.get('遗物编号')}，与填报编号 {number} 不一致"
                )
            return card
        matches = artifact_service.cards_by_number(str(number).strip())
        if not matches:
            raise LookupError(f"器物编号 {number} 查无对应遗物，无法关联器物实例")
        if len(matches) > 1:
            identities = sorted(row.get("器物身份") for row in matches)
            raise ConflictError(
                f"器物编号 {number} 同时对应多件遗物 {identities}，"
                "必须凭器物身份显式认领，禁止按编号猜测归属"
            )
        return matches[0]

    @staticmethod
    def _artifact_service() -> ArtifactRegisterService:
        from app.services import service_for
        service = service_for("artifact_register")
        assert isinstance(service, ArtifactRegisterService)
        return service

    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        missing = [
            field for field in self.REQUIRED_FIELDS
            if not str(values.get(field) or "").strip()
        ]
        if missing:
            return None, missing

        number = str(values["器物编号"]).strip()
        identity = values.get("关联器物身份")
        card = self._resolve_artifact(number, identity)

        rows = store.rows(self.MODULE)
        entry: dict[str, Any] = {"id": max((int(row.get("id", 0)) for row in rows), default=0) + 1}
        entry.update({field: values.get(field) for field in self.LIST_FIELDS})
        entry["器物编号"] = card.get("遗物编号")
        entry["关联器物身份"] = card.get("器物身份")
        entry["关联遗物类型"] = card.get("遗物类型")
        entry["编号沿革"] = [
            {"旧器物编号": None, "新器物编号": card.get("遗物编号"),
             "时间": now_iso(), "依据": "登记时按器物身份认领"}
        ]
        entry["搁置状态"] = None
        entry["status"] = self.STATUS_ORDER[0]
        entry["pending"] = True
        entry["abnormal"] = False
        rows.append(entry)
        return entry, []

    def _run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if action not in self.ACTION_RULES:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"

        identity = entry.get("关联器物身份")
        card = self._artifact_service().card_by_identity(identity) if identity else None
        if card is None:
            return None, (
                f"类型稿关联的器物身份 {identity} 已不存在，"
                "请先核对遗物登记，不能在脱离器物实例的情况下推进分期"
            )

        # 关联遗物正在勘正：稿件按原稿保留并搁置，勘正完成后可凭原稿继续重试。
        if self._artifact_service().is_correcting(card):
            correction_ids = card.get("相关勘正", [])
            correction_id = correction_ids[-1] if correction_ids else None
            # 搁置事实写进统一台账（独立留痕），而不是写在会随事务回滚的卡片上。
            self._artifact_service().record_external_hold(
                kind="类型复核",
                request_number=card.get("遗物编号"),
                reason=f"关联遗物正在重编号勘正（{correction_id}），分期复核搁置，原稿保留",
                payload={
                    "类型稿id": entry["id"],
                    "动作": action,
                    "关联器物身份": identity,
                    "器型类型": entry.get("器型类型"),
                    "分期断代": entry.get("分期断代"),
                },
            )
            # 抛出领域异常触发 store 的「卡片回滚 + 台账重放」：稿件状态保持原样，
            # 绝不静默推进或用最近登记覆盖原稿。
            raise HeldRequestError(
                f"关联器物身份 {identity} 正在重编号勘正，动作「{action}」已按原稿搁置，"
                "勘正完成后可凭原稿继续，类型结论不会串到其他同号遗物"
            )

        # 勘正已完成但稿件编号滞后：按身份自动跟随到新编号后再推进。
        if entry.get("器物编号") != card.get("遗物编号"):
            entry.setdefault("编号沿革", []).append(
                {"旧器物编号": entry.get("器物编号"),
                 "新器物编号": card.get("遗物编号"),
                 "时间": now_iso(), "依据": "重试时按器物身份自动跟随"}
            )
            entry["器物编号"] = card.get("遗物编号")
        entry["搁置状态"] = None
        target = self.ACTION_RULES[action]
        entry["status"] = target
        entry["pending"] = target not in ("已确认", self.STATUS_ORDER[-1])
        return entry, f"{self.ENTITY}已{action}"


class ConflictError(ValueError):
    """器物归属不唯一，必须显式凭身份认领。"""
