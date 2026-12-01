"""重编号勘正的边界与安全规则验收。

运行：
    WORKBENCH_DB=runtime/edge.sqlite3 .venv/bin/python -I scripts/edge_cases.py
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services import service_for  # noqa: E402
from app.services.artifact_register import ConflictError, HeldRequestError  # noqa: E402
from app.services.ceramic_typology import ConflictError as CeramicConflict  # noqa: E402
from app.store import store  # noqa: E402

art = service_for("artifact_register")
cer = service_for("ceramic_typology")
PASS = 0
FAIL = 0


def check(label, condition, detail=""):
    global PASS, FAIL
    if condition:
        PASS += 1
        print(f"  ✅ {label}")
    else:
        FAIL += 1
        print(f"  ❌ {label} {detail}")


def expect(label, error_type, fn):
    try:
        fn()
    except error_type as exc:
        global PASS
        PASS += 1
        print(f"  ✅ {label}（{exc}）")
        return
    global FAIL
    FAIL += 1
    print(f"  ❌ {label}：未抛出 {error_type.__name__}")


def main() -> int:
    db = Path(os.environ.get("WORKBENCH_DB", "runtime/edge.sqlite3"))
    if db.exists():
        db.unlink()
    store.__init__()

    print("\n=== E1 类型稿撞号编号必须凭器物身份显式认领 ===")
    expect("无身份登记 Q07 类型稿被拒绝", CeramicConflict,
           lambda: cer.create_entry({
               "器物编号": "Q07", "器型类型": "X", "纹饰描述": "Y"}))
    entry, missing = cer.create_entry({
        "器物编号": "Q07", "器型类型": "残片分型", "纹饰描述": "绳纹",
        "关联器物身份": "ART-0005"})
    check("凭身份可认领残片实例", entry and entry["关联器物身份"] == "ART-0005"
          and entry["器物编号"] == "Q07")
    expect("错误身份与编号不一致被拒绝", ValueError,
           lambda: cer.create_entry({
               "器物编号": "ARTI-0001", "器型类型": "X", "纹饰描述": "Y",
               "关联器物身份": "ART-0005"}))
    expect("不存在的身份被拒绝", LookupError,
           lambda: cer.create_entry({
               "器物编号": "Q07", "器型类型": "X", "纹饰描述": "Y",
               "关联器物身份": "ART-9999"}))

    print("\n=== E2 入库核验参数与未知实体 ===")
    expect("编号与身份都不给报错", ValueError,
           lambda: art.verify_intake())
    expect("未知身份核验报错", LookupError,
           lambda: art.verify_intake(artifact_identity="ART-9999"))
    expect("未知编号核验报错", LookupError,
           lambda: art.verify_intake(artifact_number="NOPE"))

    print("\n=== E3 历史旧卡 legacy 通道允许补录撞号，但普通登记仍唯一 ===")
    legacy, _ = art.create_entry({
        "遗物编号": "Q07", "出土地点": "旧档补录", "出土层位": "第5层",
        "遗物类型": "骨器", "器物名称": "骨锥", "legacy": True})
    check("legacy 补录成功且标记历史旧卡",
          legacy and legacy["旧卡来源"] == "历史旧卡" and legacy["编号冲突"] is True)
    expect("普通登记仍拒绝 Q07", ConflictError,
           lambda: art.create_entry({
               "遗物编号": "Q07", "出土地点": "新", "出土层位": "x"}))

    print("\n=== E4 勘正撤销：解除冻结，编号与依据原样保留 ===")
    with store.edit("artifact_register"):
        corr = art.open_correction(
            old_number="Q07", artifact_identity="ART-0004", new_number="Q07-T")
    cid = corr["id"]
    expect("进行中不能重复发起勘正", ConflictError,
           lambda: art.open_correction(
               old_number="Q07", artifact_identity="ART-0004", new_number="Q07-U"))
    with store.edit("artifact_register"):
        cancelled = art.cancel_correction(cid, reason="信息待补")
    mirror = art.card_by_identity("ART-0004")
    check("撤销后铜镜仍为 Q07", mirror["遗物编号"] == "Q07")
    check("撤销后冻结解除", not art.is_correcting(mirror))
    check("勘正单标记已撤销并保留原因",
          cancelled["status"] == "已撤销" and cancelled["撤销原因"] == "信息待补")
    expect("已撤销勘正不能再撤销", ConflictError,
           lambda: art.cancel_correction(cid))
    check("撤销台账仍持久可查",
          any(c["id"] == cid and c["status"] == "已撤销" for c in art.list_corrections()))

    print("\n=== E5 撤销后可重新发起并正常办结，沿革不丢 ===")
    with store.edit("artifact_register"):
        corr2 = art.open_correction(
            old_number="Q07", artifact_identity="ART-0004", new_number="Q07-M")
    with store.edit("artifact_register"):
        art.complete_correction(corr2["id"])
    mirror = art.card_by_identity("ART-0004")
    check("重新勘正后铜镜改为 Q07-M", mirror["遗物编号"] == "Q07-M")
    history = art.correction_history(mirror["id"])
    check("沿革同时保留撤销单与完成单",
          {c["status"] for c in history["corrections"]} >= {"已撤销", "已完成"})

    print("\n=== E6 勘正办结后类型稿跟随，残片稿不受影响 ===")
    shard_draft = next(d for d in store.rows("ceramic_typology")
                       if d.get("关联器物身份") == "ART-0005")
    mirror_draft = next(d for d in store.rows("ceramic_typology")
                        if d.get("关联器物身份") == "ART-0004")
    check("铜镜稿跟随 Q07-M", mirror_draft["器物编号"] == "Q07-M")
    check("残片稿仍是 Q07，定类不串号",
          shard_draft["器物编号"] == "Q07" and shard_draft["器型类型"] == "残片分型")

    print(f"\n============ 边界验收结果：通过 {PASS} 项，失败 {FAIL} 项 ============")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
