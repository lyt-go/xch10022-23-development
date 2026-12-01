"""Q07 场景的 HTTP 端到端验收：对真实运行的 uvicorn 进程发请求。

先启动服务（使用独立测试库）：
    WORKBENCH_DB=runtime/http_live.sqlite3 .venv/bin/uvicorn app.main:app --port 8011
再运行：
    .venv/bin/python -I scripts/http_scenario_q07.py
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

BASE = "http://127.0.0.1:8015"
PASS = 0
FAIL = 0

# 显式禁用环境代理，避免 urllib 经代理或地址族解析导致连接被拒。
_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def check(label: str, condition: bool, detail: str = "") -> None:
    global PASS, FAIL
    if condition:
        PASS += 1
        print(f"  ✅ {label}")
    else:
        FAIL += 1
        print(f"  ❌ {label} {detail}")


def call(method: str, path: str, body: dict | None = None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        BASE + path, data=data, method=method,
        headers={"Content-Type": "application/json"})
    try:
        with _opener.open(req) as resp:
            return resp.status, json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode())


def main() -> int:
    print("\n=== H0 健康检查与旧卡数据 ===")
    check("健康检查 200", call("GET", "/api/health")[0] == 200)
    status, payload = call("GET", "/api/artifact_register?size=200")
    cards = [r for r in payload["items"] if r["遗物编号"] == "Q07"]
    check("列表接口能查到两张 Q07 旧卡", status == 200 and len(cards) == 2)

    print("\n=== H1 普通登记撞号返回 409 ===")
    status, payload = call("POST", "/api/artifact_register", {"values": {
        "遗物编号": "Q07", "出土地点": "乙区", "出土层位": "第1层"}})
    check("撞号登记被 409 拒绝", status == 409)

    print("\n=== H2 发起勘正 ===")
    status, payload = call("POST", "/api/artifact_register/corrections", {
        "old_number": "Q07", "artifact_identity": "ART-0004",
        "new_number": "Q07-M", "reason": "消解 Q07 撞号"})
    check("勘正创建 200", status == 200)
    corr_id = payload["correction"]["id"]
    check("返回改正前层位快照",
          payload["correction"]["改正前记录"]["出土层位"] == "第3层")

    print("\n=== H3 勘正期间入库/登记/复核被搁置（409 且留痕） ===")
    s1, p1 = call("POST", "/api/artifact_register/intake-verifications",
                  {"artifact_number": "Q07", "operator": "仓管乙"})
    check("按编号入库核验搁置 409", s1 == 409 and "搁置" in p1["detail"])
    s2, p2 = call("POST", "/api/artifact_register", {"values": {
        "遗物编号": "Q07", "出土地点": "丙区", "出土层位": "第2层",
        "遗物类型": "石斧", "器物名称": "石斧"}})
    check("同号登记搁置 409", s2 == 409 and "搁置" in p2["detail"])
    s3, p3 = call("POST", "/api/ceramic_typology/4/actions", {"action": "提交复核"})
    check("类型稿复核搁置 409", s3 == 409 and "勘正" in p3["detail"])
    status, holds = call("GET", "/api/artifact_register/holds")
    check("搁置台账可查且覆盖入库/登记/复核三类",
          holds["total"] == 3
          and {h["kind"] for h in holds["items"]}
          == {"入库核验", "遗物登记", "类型复核"})

    print("\n=== H4 凭器物身份核验残片（独立实体不被卡住） ===")
    s4, p4 = call("POST", "/api/artifact_register/intake-verifications",
                  {"artifact_identity": "ART-0005", "operator": "仓管乙"})
    check("身份核验 200 且 1 张凭据",
          s4 == 200 and p4["credential_count"] == 1
          and p4["artifact_identity"] == "ART-0005")

    print("\n=== H5 办结勘正并回查沿革 ===")
    s5, p5 = call("POST", f"/api/artifact_register/corrections/{corr_id}/complete")
    check("勘正办结 200", s5 == 200 and p5["correction"]["status"] == "已完成")
    status, journal = call("GET", "/api/artifact_register/corrections")
    check("勘正沿革接口持久可查", journal["total"] == 1
          and journal["items"][0]["旧编号"] == "Q07")
    status, history = call("GET", "/api/artifact_register/4/correction-history")
    check("铜镜卡片沿革含改号记录",
          status == 200
          and any("Q07 → Q07-M" in h["说明"] for h in history["card_history"]))

    print("\n=== H6 原稿重试分期复核 ===")
    s6, p6 = call("POST", "/api/ceramic_typology/4/actions", {"action": "提交复核"})
    check("重试成功推进到已分期",
          s6 == 200 and p6["entry"]["status"] == "已分期"
          and p6["entry"]["器物编号"] == "Q07-M")

    print("\n=== H7 新旧编号入库核验与凭据统计 ===")
    _, pm = call("POST", "/api/artifact_register/intake-verifications",
                 {"artifact_number": "Q07-M", "operator": "仓管甲"})
    _, pq = call("POST", "/api/artifact_register/intake-verifications",
                 {"artifact_number": "Q07", "operator": "仓管乙"})
    check("新号 Q07-M 解析到铜镜", pm["artifact_identity"] == "ART-0004")
    check("旧号 Q07 解析到残片", pq["artifact_identity"] == "ART-0005")
    check("残片凭据仍为 1 张（不重复签发）", pq["credential_count"] == 1)
    check("铜镜凭据 1 张", pm["credential_count"] == 1)

    print("\n=== H8 搁置申请已随勘正办结自动放行 ===")
    status, final_holds = call("GET", "/api/artifact_register/holds")
    check("全部搁置申请均已放行（无搁置中残留）",
          all(h["status"] != "搁置中" for h in final_holds["items"]))
    check("入库/登记/复核三类申请都有处置结论",
          {h["kind"] for h in final_holds["items"]}
          == {"入库核验", "遗物登记", "类型复核"}
          and all(h["resolution"] for h in final_holds["items"]))
    # 对已放行申请再调重试接口，应得到明确的 409 而不是重复处理。
    hold_id = final_holds["items"][0]["id"]
    sh, _ = call("POST", f"/api/artifact_register/holds/{hold_id}/retry")
    check("对已放行申请再次重试返回 409", sh == 409)

    print("\n=== H9 重复办结被拒绝、未知模块 404 ===")
    check("重复办结被 409",
          call("POST", f"/api/artifact_register/corrections/{corr_id}/complete")[0] == 409)
    check("未知模块 404", call("GET", "/api/not_a_module")[0] == 404)

    print(f"\n============ HTTP 验收结果：通过 {PASS} 项，失败 {FAIL} 项 ============")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
