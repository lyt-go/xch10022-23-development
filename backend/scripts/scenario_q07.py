"""Q07 撞号重编号勘正场景端到端验收脚本（直接驱动领域服务，断言全部业务规则）。

运行：
    WORKBENCH_DB=runtime/scenario.sqlite3 .venv/bin/python -I scripts/scenario_q07.py

覆盖：
  1. 两张旧 Q07 卡分别登记、铜镜类型稿与残片入库请求在铜镜改号期到达；
  2. 新编号唯一性校验、勘正未决不得覆盖旧依据、搁置申请持久留痕；
  3. 类型稿按器物身份认领实例，铜镜定类结论不串到残片，勘正后可凭原稿重试；
  4. 仓管凭器物身份随时核验独立实体，不被同号卡住；
  5. 回查两张旧卡与编号沿革，对新旧编号发起入库核验，核对归属与有效凭据数量。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

# 以隔离模式运行时保证能 import 到 app（脚本在 backend 目录下执行）。
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services import service_for  # noqa: E402
from app.services.artifact_register import (  # noqa: E402
    ConflictError,
    HeldRequestError,
)
from app.services.ceramic_typology import ConflictError as CeramicConflict  # noqa: E402
from app.store import store  # noqa: E402

art = service_for("artifact_register")
cer = service_for("ceramic_typology")

PASS = 0
FAIL = 0


def check(label: str, condition: bool, detail: str = "") -> None:
    global PASS, FAIL
    if condition:
        PASS += 1
        print(f"  ✅ {label}")
    else:
        FAIL += 1
        print(f"  ❌ {label} {detail}")


def expect_raises(label: str, error_type, callable_) -> object:
    try:
        callable_()
    except error_type as exc:
        print(f"  ✅ {label}（{exc}）")
        global PASS
        PASS += 1
        return exc
    global FAIL
    FAIL += 1
    print(f"  ❌ {label}：未抛出 {error_type.__name__}")
    return None


def refresh() -> None:
    """事务提交后卡片会从 JSON 重新加载，重新按身份取最新快照。"""
    global mirror, shard, draft
    mirror = art.card_by_identity("ART-0004")
    shard = art.card_by_identity("ART-0005")
    draft = next(d for d in store.rows("ceramic_typology")
                 if d.get("关联器物身份") == "ART-0004")


def main() -> int:
    global mirror, shard, draft
    db = Path(os.environ.get("WORKBENCH_DB", "runtime/scenario.sqlite3"))
    if db.exists():
        db.unlink()
    # 重新初始化 store 以使用干净库。
    store.__init__()

    print("\n=== 步骤0：确认两张历史旧卡 Q07 与铜镜类型稿 ===")
    q07_cards = art.cards_by_number("Q07")
    check("两张旧卡共用编号 Q07", len(q07_cards) == 2)
    mirror = art.card_by_identity("ART-0004")
    shard = art.card_by_identity("ART-0005")
    check("ART-0004 是铜镜", mirror and mirror["遗物类型"] == "铜镜")
    check("ART-0005 是残片", shard and shard["遗物类型"] == "残片")
    check("两张旧卡都标记编号冲突", mirror["编号冲突"] and shard["编号冲突"])
    check("两张旧卡出土层位不同且可回查",
          mirror["出土层位"] == "第3层" and shard["出土层位"] == "第4层")
    draft = next(d for d in store.rows("ceramic_typology")
                 if d.get("关联器物身份") == "ART-0004")
    check("铜镜类型稿凭身份绑定、结论为西汉中期连弧纹镜",
          draft["器型类型"] == "连弧纹镜" and draft["分期断代"] == "西汉中期")

    print("\n=== 步骤1：分别登记两件旧 Q07（历史旧卡通道保留撞号事实） ===")
    # 旧卡已在种子中；这里验证普通登记通道的唯一性校验。
    expect_raises("普通登记不得再用已占用编号 Q07", ConflictError,
                  lambda: art.create_entry({
                      "遗物编号": "Q07", "出土地点": "乙区", "出土层位": "第1层",
                      "遗物类型": "陶罐", "器物名称": "测试罐"}))

    print("\n=== 步骤2：发起铜镜重编号勘正 Q07 → Q07-M（镜改号，残片留 Q07） ===")
    expect_raises("新编号与旧编号相同必须拒绝", ConflictError,
                  lambda: art.open_correction(
                      old_number="Q07", artifact_identity="ART-0004", new_number="Q07"))
    expect_raises("身份与旧编号不符必须拒绝", ConflictError,
                  lambda: art.open_correction(
                      old_number="Q07", artifact_identity="ART-0004", new_number="ARTI-0001"))
    with store.edit("artifact_register"):
        correction = art.open_correction(
            old_number="Q07", artifact_identity="ART-0004",
            new_number="Q07-M", reason="消解铜镜与残片的 Q07 撞号")
    corr_id = correction["id"]
    refresh()
    check("勘正单已建立并处于进行中", correction["status"] == "进行中")
    check("勘正单保存改正前确切记录（含出土层位第3层）",
          correction["改正前记录"]["出土层位"] == "第3层"
          and correction["改正前记录"]["遗物编号"] == "Q07")
    check("同号卡片全部进入勘正冻结",
          art.is_correcting(mirror) and art.is_correcting(shard))

    print("\n=== 步骤3：勘正未决期间各请求到达，均不得悄悄覆盖旧依据 ===")
    # 3a. 仓管用 Q07 办残片入库 → 编号归属不明，搁置。
    expect_raises("按 Q07 入库核验因勘正被搁置", HeldRequestError,
                  lambda: art.verify_intake(artifact_number="Q07", operator="仓管乙"))
    holds = art.list_holds()
    check("入库请求已持久化为搁置申请", len(holds) == 1 and holds[0]["status"] == "搁置中")
    # 3b. 又一份同号登记请求 → 同样搁置而不是覆盖。
    expect_raises("勘正期间同号新登记被搁置留痕", HeldRequestError,
                  lambda: art.create_entry({
                      "遗物编号": "Q07", "出土地点": "丙区", "出土层位": "第2层",
                      "遗物类型": "石斧", "器物名称": "石斧"}))
    holds = art.list_holds()
    check("搁置申请累计 2 条且都保留原申请内容",
          len(holds) == 2
          and holds[1]["payload"].get("遗物类型") == "石斧"
          and all(h["status"] == "搁置中" for h in holds))
    # 3c. 类型稿提交复核 → 关联遗物勘正中，按原稿搁置（抛领域异常并写入搁置台账）。
    refresh()
    shelved = expect_raises("类型稿复核被搁置且原稿不推进", HeldRequestError,
                            lambda: cer.run_action(draft["id"], "提交复核"))
    refresh()
    check("类型稿状态仍停留在已鉴定（原稿保留）", draft["status"] == "已鉴定")
    check("类型复核已登记到搁置台账",
          any(h["kind"] == "类型复核" and h["status"] == "搁置中" for h in art.list_holds()))
    # 3d. 勘正卡片普通动作冻结。
    frozen, freeze_msg = art.run_action(mirror["id"], "入库归档")
    check("勘正中卡片状态动作冻结", frozen is None and "勘正" in freeze_msg)

    print("\n=== 步骤4：仓管凭器物身份核验独立实体，不被同号卡住 ===")
    with store.edit("artifact_register"):
        verify_shard = art.verify_intake(artifact_identity="ART-0005", operator="仓管乙")
    refresh()
    check("残片凭身份核验通过并签发 1 张凭据",
          verify_shard["ok"] and verify_shard["credential_count"] == 1
          and verify_shard["artifact_number"] == "Q07")
    check("残片已入库且登记的仍是旧号 Q07", shard["status"] == "已入库")
    check("身份核验没有碰铜镜卡片", mirror["status"] == "勘正中")

    print("\n=== 步骤5：办结勘正，铜镜启用 Q07-M，类型稿按身份跟随 ===")
    # 办结前再确认新编号唯一规则：另立一张占用 Q07-M 的卡片会被唯一性挡住。
    expect_raises("新编号被占用时无法再发起勘正", ConflictError,
                  lambda: art.open_correction(
                      old_number="Q07", artifact_identity="ART-0005", new_number="Q07-M"))
    with store.edit("artifact_register"):
        done = art.complete_correction(corr_id)
    refresh()
    check("勘正单已完成", done["status"] == "已完成" and done["完成时间"])
    check("铜镜编号改为 Q07-M、身份不变",
          mirror["遗物编号"] == "Q07-M" and mirror["器物身份"] == "ART-0004")
    check("残片保留 Q07", shard["遗物编号"] == "Q07")
    check("残片撞号事实消解（不再标记冲突）", shard["编号冲突"] is False)
    check("Q07 现在唯一对应残片一件可流通遗物",
          len(art.cards_by_number("Q07")) == 1
          and art.cards_by_number("Q07")[0]["器物身份"] == "ART-0005")
    check("Q07-M 唯一对应铜镜",
          len(art.cards_by_number("Q07-M")) == 1
          and art.cards_by_number("Q07-M")[0]["器物身份"] == "ART-0004")
    check("铜镜卡片保留完整重编号沿革",
          any("Q07 → Q07-M" in h["说明"] for h in mirror["重编号沿革"]))
    check("类型稿编号自动跟随为 Q07-M，身份仍是铜镜",
          draft["器物编号"] == "Q07-M" and draft["关联器物身份"] == "ART-0004")
    check("铜镜定类结论没有流到残片",
          draft["器型类型"] == "连弧纹镜"
          and not any(d.get("关联器物身份") == "ART-0005"
                      and d.get("器型类型") == "连弧纹镜"
                      for d in store.rows("ceramic_typology")))
    check("类型稿此前的搁置已随勘正办结放行",
          not any(h["kind"] == "类型复核" and h["status"] == "搁置中"
                  for h in art.list_holds()))
    check("搁置申请在勘正办结后放行可重试",
          all(h["status"] in ("可重试", "已随核验释放") for h in art.list_holds()))

    print("\n=== 步骤6：用原稿重试分期复核 ===")
    result, message = cer.run_action(draft["id"], "提交复核")
    refresh()
    check("原稿重试成功，类型稿推进到已分期",
          result is not None and result["status"] == "已分期"
          and draft["status"] == "已分期")
    check("重试后稿件编号仍为新号 Q07-M", draft["器物编号"] == "Q07-M")

    print("\n=== 步骤7：回查两张旧卡与新旧编号入库核验，核对归属与凭据数 ===")
    history_mirror = art.correction_history(mirror["id"])
    history_shard = art.correction_history(shard["id"])
    check("铜镜沿革可回查改正前 Q07 与层位第3层",
          history_mirror["card_history"][0]["编号"] == "Q07"
          and history_mirror["card_history"][0]["出土层位"] == "第3层"
          and any(c["id"] == corr_id for c in history_mirror["corrections"]))
    check("残片沿革保留 Q07 与层位第4层，且无改号记录",
          history_shard["current_number"] == "Q07"
          and history_shard["card_history"][0]["出土层位"] == "第4层"
          and history_shard["corrections"] == [])
    journal = art.list_corrections()
    check("勘正台账持久保留全部沿革", len(journal) == 1 and journal[0]["改正前记录"])

    # 新编号 Q07-M 入库核验（铜镜）。
    with store.edit("artifact_register"):
        verify_mirror = art.verify_intake(artifact_number="Q07-M", operator="仓管甲")
    check("按新编号 Q07-M 核验唯一解析到铜镜",
          verify_mirror["artifact_identity"] == "ART-0004"
          and verify_mirror["credential_count"] == 1)
    # 旧编号 Q07 入库核验（残片），现在应唯一解析。
    with store.edit("artifact_register"):
        verify_q07 = art.verify_intake(artifact_number="Q07", operator="仓管乙")
    refresh()
    check("按旧编号 Q07 核验唯一解析到残片",
          verify_q07["artifact_identity"] == "ART-0005")
    check("残片不重复签发凭据，有效凭据仍为 1 张",
          verify_q07["credential_count"] == 1
          and len(shard["入库凭据"]) == 1)
    check("铜镜有效凭据 1 张、残片有效凭据 1 张，归属互不混淆",
          len(mirror["入库凭据"]) == 1 and len(shard["入库凭据"]) == 1
          and mirror["入库凭据"][0]["器物身份"] == "ART-0004"
          and shard["入库凭据"][0]["器物身份"] == "ART-0005")

    print("\n=== 步骤8：持久化验证——重新打开数据库，沿革与凭据仍在 ===")
    fresh_store = type(store)()
    fresh_cards = {r["器物身份"]: r for r in fresh_store.rows("artifact_register")
                   if r.get("器物身份")}
    check("重开库后铜镜仍是 Q07-M 且沿革保留",
          fresh_cards["ART-0004"]["遗物编号"] == "Q07-M"
          and len(fresh_cards["ART-0004"]["重编号沿革"]) >= 2)
    fresh_holds = fresh_store.ledger_get("held_requests")
    check("重开库后搁置台账与勘正台账仍在",
          len(fresh_store.ledger_get("renumber_corrections")) == 1
          and len(fresh_holds) >= 2
          and {h["kind"] for h in fresh_holds} >= {"入库核验", "遗物登记", "类型复核"})

    print(f"\n============ 验收结果：通过 {PASS} 项，失败 {FAIL} 项 ============")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
