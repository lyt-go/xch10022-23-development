"""通用接口契约；模块字段由领域服务持有，不再为每个模块复制一份模型类。"""
from __future__ import annotations

from typing import Any, Generic, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T")


class PageResult(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int = 1
    size: int = 20


class ActionResult(BaseModel):
    ok: bool
    message: str
    entry: dict[str, Any] | None = None


class EntryPayload(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict)
    remark: str | None = None


class ActionPayload(BaseModel):
    action: str
    remark: str | None = None


class CorrectionPayload(BaseModel):
    """重编号勘正请求：指定旧编号、要认领改正的器物身份、改用的新编号。"""
    old_number: str
    artifact_identity: str
    new_number: str
    reason: str | None = None
    operator: str | None = None


class IntakeVerifyPayload(BaseModel):
    """入库核验请求：可凭器物编号或稳定器物身份发起，二者任选其一。"""
    artifact_number: str | None = None
    artifact_identity: str | None = None
    operator: str | None = None
