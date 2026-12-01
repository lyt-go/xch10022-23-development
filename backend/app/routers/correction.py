"""重编号勘正与入库核验专用接口。

这些接口不属于通用卡片动作，单独成路由并在通用资源路由之前注册，
避免被 ``/api/{module}/{entry_id}`` 动态路径抢先匹配。

注意：领域异常必须在 ``store.edit`` 事务块内部捕获，让上下文管理器正常退出，
再在块外转换为 HTTP 错误。否则异常被换成 HTTPException 后，store 无法识别为
领域异常，会把异常前写入的搁置/勘正台账一并回滚。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException

from app.schemas import CorrectionPayload, IntakeVerifyPayload
from app.services import service_for
from app.services.artifact_register import (
    ArtifactRegisterService,
    ConflictError,
    HeldRequestError,
)
from app.store import store

router = APIRouter(prefix="/api/artifact_register", tags=["重编号勘正"])

DOMAIN_ERRORS = (ConflictError, HeldRequestError, LookupError, ValueError)


def artifact_service() -> ArtifactRegisterService:
    service = service_for("artifact_register")
    assert isinstance(service, ArtifactRegisterService)
    return service


def raise_http(exc: Exception) -> None:
    """事务结束后把领域异常映射为合适的 HTTP 状态码。"""
    if isinstance(exc, HeldRequestError):
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if isinstance(exc, (ConflictError, LookupError)):
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/corrections")
def open_correction(payload: CorrectionPayload) -> dict[str, Any]:
    """发起重编号勘正：旧编号进入勘正冻结，沿革与改正前记录持久留痕。"""
    service = artifact_service()
    error: Exception | None = None
    with store.edit("artifact_register"):
        try:
            correction = service.open_correction(
                old_number=payload.old_number,
                artifact_identity=payload.artifact_identity,
                new_number=payload.new_number,
                reason=payload.reason,
                operator=None,
            )
        except DOMAIN_ERRORS as exc:
            error = exc
    if error is not None:
        raise_http(error)
    return {"ok": True, "message": f"勘正单 {correction['id']} 已建立，同号旧卡进入勘正冻结",
            "correction": correction}


@router.get("/corrections")
def list_corrections() -> dict[str, Any]:
    """回查重编号勘正沿革（含改正前确切记录与出土层位快照）。"""
    service = artifact_service()
    items = service.list_corrections()
    return {"items": items, "total": len(items)}


@router.post("/corrections/{correction_id}/complete")
def complete_correction(correction_id: str) -> dict[str, Any]:
    """办结勘正：目标遗物启用新编号，类型稿按器物身份跟随，搁置申请放行。"""
    service = artifact_service()
    error: Exception | None = None
    with store.edit("artifact_register"):
        try:
            correction = service.complete_correction(correction_id)
        except DOMAIN_ERRORS as exc:
            error = exc
    if error is not None:
        raise_http(error)
    return {"ok": True, "message": f"勘正单 {correction_id} 已办结，编号沿革已持久保留",
            "correction": correction}


@router.post("/corrections/{correction_id}/cancel")
def cancel_correction(correction_id: str) -> dict[str, Any]:
    """撤销勘正：解除冻结，旧编号依据原样保留，不做任何覆盖。"""
    service = artifact_service()
    error: Exception | None = None
    with store.edit("artifact_register"):
        try:
            correction = service.cancel_correction(correction_id)
        except DOMAIN_ERRORS as exc:
            error = exc
    if error is not None:
        raise_http(error)
    return {"ok": True, "message": f"勘正单 {correction_id} 已撤销", "correction": correction}


@router.get("/{entry_id}/correction-history")
def correction_history(entry_id: int) -> dict[str, Any]:
    """按卡片回查单件遗物的完整重编号沿革。"""
    try:
        return artifact_service().correction_history(entry_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/intake-verifications")
def verify_intake(payload: IntakeVerifyPayload) -> dict[str, Any]:
    """入库核验：按编号须唯一解析，按器物身份随时可验独立实体。"""
    service = artifact_service()
    error: Exception | None = None
    with store.edit("artifact_register"):
        try:
            result = service.verify_intake(
                artifact_number=payload.artifact_number,
                artifact_identity=payload.artifact_identity,
                operator=payload.operator,
            )
        except DOMAIN_ERRORS as exc:
            error = exc
    if error is not None:
        raise_http(error)
    return result


@router.get("/holds")
def list_holds() -> dict[str, Any]:
    """查看勘正期间被搁置的登记/核验/复核申请。"""
    items = artifact_service().list_holds()
    return {"items": items, "total": len(items)}


@router.post("/holds/{hold_id}/retry")
def retry_hold(hold_id: str) -> dict[str, Any]:
    """勘正办结后重试搁置申请，确认其已可按原稿/原申请继续办理。"""
    service = artifact_service()
    error: Exception | None = None
    with store.edit("artifact_register"):
        try:
            hold = service.retry_hold(hold_id)
        except DOMAIN_ERRORS as exc:
            error = exc
    if error is not None:
        raise_http(error)
    return {"ok": True, "message": f"搁置申请 {hold_id} 已放行，可按原申请重试", "hold": hold}
