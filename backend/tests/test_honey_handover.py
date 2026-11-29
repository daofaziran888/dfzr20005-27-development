"""在制采收交接 × 设备检修停用 端到端业务测试。

场景：登记 24 框蜜脾，A 工位加工 10 框时收到封停通知停机，
派 B 工位接余下 14 框；B 开工前 A 提前复机，重提原交接单不增加完成框数；
最终核对两台机器各自记录与累计总完成量。
"""
import pytest

from app.store import store
from app.services import service_for


# 种子数据中的两台采收工位设备（见 app/seed.py）
STATION_A = "电动摇蜜机 A工位"
STATION_B = "电动摇蜜机 B工位"


@pytest.fixture()
def extract_24():
    """登记一个 24 框的新采收批次并确认，返回批次 ID。"""
    svc = service_for("honey_extract")
    entry, missing = svc.create_entry({
        "采收日期": "2026-11-29", "蜜脾数量": 24, "含水率": "18.2%",
        "加工设备": STATION_A, "关联蜂群": 1, "关联蜂场": 1,
    })
    assert entry is not None, f"采收批次登记失败：{missing}"
    confirmed, msg = svc.run_action(entry["id"], "登记采收")
    assert confirmed is not None, msg
    return entry["id"]


def _find_equip(name):
    rows = [r for r in store.rows("equip_maint") if r.get("设备名称") == name]
    assert rows, f"种子数据缺少设备：{name}"
    return rows[0]


class TestEquipmentLifecycle:
    """设备维护：开工/停机/复机状态流转。"""

    def test_start_stop_resume_flow(self):
        equip = service_for("equip_maint")
        record = _find_equip(STATION_A)

        # 种子数据中 A 工位已开工（运行中），重复开工被拒绝
        _, msg = equip.run_action(record["id"], "开工")
        assert "无需重复开工" in msg

        # 停机：进入检修停用
        stopped, msg = equip.run_action(record["id"], "停机")
        assert stopped is not None, msg
        assert stopped["设备状态"] == "检修停用"
        assert stopped["abnormal"] is True
        assert stopped["停机时间"]
        assert store.equipment_status(STATION_A) == "检修停用"

        # 检修停用中不得再次开工
        _, msg = equip.run_action(record["id"], "开工")
        assert "检修停用" in msg

        # 复机：恢复运行中（提前恢复也允许，由采收侧交接单控制接续）
        resumed, msg = equip.run_action(record["id"], "复机")
        assert resumed is not None, msg
        assert resumed["设备状态"] == "运行中"
        assert resumed["复机时间"]
        assert store.equipment_status(STATION_A) == "运行中"

        # 未停机不能复机
        _, msg = equip.run_action(record["id"], "复机")
        assert "不在检修停用状态" in msg

    def test_cannot_start_new_extract_on_stopped_equipment(self, extract_24):
        """停用生效后不得在检修中的工位开新采收。"""
        equip = service_for("equip_maint")
        record = _find_equip(STATION_B)
        # 前置：B 工位运行中 → 停机
        stopped, _ = equip.run_action(record["id"], "停机")
        assert stopped["设备状态"] == "检修停用"
        try:
            extract_svc = service_for("honey_extract")
            entry, missing = extract_svc.create_entry({
                "采收日期": "2026-11-29", "蜜脾数量": 8, "含水率": "18.0%",
                "加工设备": STATION_B, "关联蜂群": 1, "关联蜂场": 1,
            })
            assert entry is None
            assert "检修停用" in missing[0]

            # 已存在草稿采收批次在停用工位上也不能提交确认
            draft, _ = extract_svc.create_entry({
                "采收日期": "2026-11-29", "蜜脾数量": 8, "含水率": "18.0%",
                "加工设备": STATION_A, "关联蜂群": 1, "关联蜂场": 1,
            })
            draft["加工设备"] = STATION_B
            ok, msg = extract_svc.validate_action(draft, "提交确认")
            assert ok is False
            assert "检修停用" in msg
        finally:
            equip.run_action(record["id"], "复机")


class TestHandoverScenario:
    """A 做 10 框停机派 B，B 接 14 框的完整交接故事。"""

    def test_full_handover_story(self, extract_24):
        extract_id = extract_24
        equip_svc = service_for("equip_maint")
        log_svc = service_for("honey_work_log")
        handover_svc = service_for("honey_handover")

        record_a = _find_equip(STATION_A)
        record_b = _find_equip(STATION_B)

        # 1) A 工位登记 10 框加工记录并开工、确认
        log_a, missing = log_svc.create_entry({
            "关联采收批次": extract_id, "加工设备": STATION_A, "处理框数": 10,
            "负责人": "刘队长",
        })
        assert log_a is not None, f"登记 A 工位加工失败：{missing}"
        started, msg = log_svc.run_action(log_a["id"], "开工")
        assert started is not None, msg
        assert started["status"] == "加工中" and started["开工时间"]
        confirmed_a, msg = log_svc.run_action(log_a["id"], "确认采收")
        assert confirmed_a is not None, msg
        assert store.confirmed_frames(extract_id) == 10

        # 2) A 收到封停通知，设备维护登记停机
        stopped, msg = equip_svc.run_action(record_a["id"], "停机")
        assert stopped is not None and stopped["设备状态"] == "检修停用"

        # 3) 停用生效后，A 工位不能登记新加工
        blocked, missing = log_svc.create_entry({
            "关联采收批次": extract_id, "加工设备": STATION_A, "处理框数": 2,
        })
        assert blocked is None
        assert "检修停用" in missing[0]

        # 4) 签出在制采收交接单：24 框中已完成 10，剩 14 框派 B
        # 交接单口径先拦截超过原蜜脾数量的累计快照
        overflow, missing = handover_svc.create_entry({
            "关联采收批次": extract_id, "原蜜脾数量": 24,
            "交接工位": STATION_A, "接手工位": STATION_B,
            "已完成框数": 25,
        })
        assert overflow is None
        assert "不能超过原蜜脾数量" in missing[0]

        handover, missing = handover_svc.create_entry({
            "关联采收批次": extract_id, "原蜜脾数量": 24,
            "交接工位": STATION_A, "接手工位": STATION_B,
            "已完成框数": 10, "负责人": "刘队长",
        })
        assert handover is not None, f"交接单登记失败：{missing}"
        assert handover["交接单号"].startswith(f"HAND-{extract_id}-")
        assert handover["剩余待加工"] == 14
        assert handover["交接框数"] == 14
        assert handover["status"] == "待加工"

        # 同一采收批次只能有一份生效交接单，重复签出被拦截
        duplicate, missing = handover_svc.create_entry({
            "关联采收批次": extract_id, "原蜜脾数量": 24,
            "交接工位": STATION_A, "接手工位": STATION_B,
            "已完成框数": 10,
        })
        assert duplicate is None
        assert "已有生效交接单" in missing[0]

        # 5) 跨工位累计完成量硬上限：A 已确认 10 框，再登记 20 框将超过 24 框
        equip_svc.run_action(record_a["id"], "复机")
        too_many, missing = log_svc.create_entry({
            "关联采收批次": extract_id, "加工设备": STATION_A, "处理框数": 20,
        })
        assert too_many is None
        assert "超过采收批次原蜜脾数量" in missing[0]

        # 6) B 开工前 A 提前复机（复机与在制交接不冲突，交接单继续有效）
        assert store.equipment_status(STATION_A) == "运行中"
        active = store.active_handover(extract_id)
        assert active is not None and active["id"] == handover["id"]

        # 7) 重提原交接：已完成框数仍为 10，不增加已完成框数
        resubmitted, msg = handover_svc.run_action(handover["id"], "重提交接")
        assert resubmitted is None  # 待加工状态不能重提，只有待重派/已撤回可重提
        assert "待重派或已撤回" in msg

        # 模拟 B 工位也无法开工 → 未加工蜜脾改派待重派
        equip_svc.run_action(record_b["id"], "停机")
        redispatched, msg = handover_svc.run_action(handover["id"], "改派待重派")
        assert redispatched is not None, msg
        assert redispatched["status"] == "待重派"
        assert redispatched["abnormal"] is True

        # 待重派期间 B 不能登记加工
        blocked_b, missing = log_svc.create_entry({
            "关联采收批次": extract_id, "加工设备": STATION_B, "处理框数": 14,
        })
        assert blocked_b is None
        assert "待重派" in missing[0]

        # B 复机后重提原交接：完成量回查实际加工记录，仍为 10
        equip_svc.run_action(record_b["id"], "复机")
        resubmitted, msg = handover_svc.run_action(handover["id"], "重提交接")
        assert resubmitted is not None, msg
        assert resubmitted["status"] == "待加工"
        assert resubmitted["已完成框数"] == 10
        assert resubmitted["剩余待加工"] == 14

        # 8) B 工位登记并加工剩余 14 框
        log_b, missing = log_svc.create_entry({
            "关联采收批次": extract_id, "加工设备": STATION_B, "处理框数": 14,
            "负责人": "刘队长",
        })
        assert log_b is not None, f"登记 B 工位加工失败：{missing}"
        assert log_b["关联交接单"] == handover["id"]
        log_svc.run_action(log_b["id"], "开工")
        confirmed_b, msg = log_svc.run_action(log_b["id"], "确认采收")
        assert confirmed_b is not None, msg

        # 9) 交接单确认采收：全部 24 框完工
        assert store.confirmed_frames(extract_id) == 24
        done, msg = handover_svc.run_action(handover["id"], "确认采收")
        assert done is not None, msg
        assert done["status"] == "已完结"
        assert done["剩余待加工"] == 0

        # 10) 汇总核对：每台机器的记录、时段、总完成量与剩余待办
        summary = handover_summary(extract_id)
        assert summary["原蜜脾数量"] == 24
        assert summary["累计已确认框数"] == 24
        assert summary["剩余待加工"] == 0
        per_machine = {row["加工设备"]: row for row in summary["工位加工汇总"]}
        assert per_machine[STATION_A]["已确认框数"] == 10
        assert per_machine[STATION_B]["已确认框数"] == 14
        # 换工位后 A 的原凭据仍可回查实际工位与时段
        assert per_machine[STATION_A]["开工时间"]
        records = {log["加工设备"]: log for log in summary["加工记录"]}
        assert records[STATION_A]["处理框数"] == 10
        assert records[STATION_B]["处理框数"] == 14
        assert records[STATION_B]["关联交接单"] == handover["id"]

    def test_handover_requires_matching_total(self, extract_24):
        """交接单原蜜脾数量必须与采收批次登记一致。"""
        handover_svc = service_for("honey_handover")
        entry, missing = handover_svc.create_entry({
            "关联采收批次": extract_24, "原蜜脾数量": 25,
            "交接工位": STATION_A, "接手工位": STATION_B,
            "已完成框数": 10,
        })
        assert entry is None
        assert "蜜脾数量" in missing[0]

    def test_handover_cannot_understate_completed(self, extract_24):
        """重办交接不得冲减已完成框数，已加工凭据保留。"""
        log_svc = service_for("honey_work_log")
        handover_svc = service_for("honey_handover")

        log_a, _ = log_svc.create_entry({
            "关联采收批次": extract_24, "加工设备": STATION_A, "处理框数": 10,
        })
        log_svc.run_action(log_a["id"], "确认采收")

        first, _ = handover_svc.create_entry({
            "关联采收批次": extract_24, "原蜜脾数量": 24,
            "交接工位": STATION_A, "接手工位": STATION_B,
            "已完成框数": 10,
        })

        # 生效交接单存在时禁止重复签出，必须重提原单
        duplicate, missing = handover_svc.create_entry({
            "关联采收批次": extract_24, "原蜜脾数量": 24,
            "交接工位": STATION_A, "接手工位": STATION_B,
            "已完成框数": 10,
        })
        assert duplicate is None
        assert "已有生效交接单" in missing[0]

        # 撤回后重办一张只报 8 框（少于历史快照 10）的交接，必须被拒绝
        handover_svc.run_action(first["id"], "撤回记录")
        under, missing = handover_svc.create_entry({
            "关联采收批次": extract_24, "原蜜脾数量": 24,
            "交接工位": STATION_A, "接手工位": STATION_B,
            "已完成框数": 8,
        })
        assert under is None
        assert "不能少于已加工凭据" in missing[0]
        assert first["已完成框数"] == 10

    def test_withdrawn_handover_can_be_resubmitted(self, extract_24):
        """已撤回的交接单可重提，重提不增加完成框数。"""
        log_svc = service_for("honey_work_log")
        handover_svc = service_for("honey_handover")

        log_a, _ = log_svc.create_entry({
            "关联采收批次": extract_24, "加工设备": STATION_A, "处理框数": 10,
        })
        log_svc.run_action(log_a["id"], "确认采收")

        handover, _ = handover_svc.create_entry({
            "关联采收批次": extract_24, "原蜜脾数量": 24,
            "交接工位": STATION_A, "接手工位": STATION_B,
            "已完成框数": 10,
        })
        withdrawn, msg = handover_svc.run_action(handover["id"], "撤回记录")
        assert withdrawn is not None and withdrawn["status"] == "已撤回"

        # 撤回后不再是生效交接单，B 可直接登记加工
        assert store.active_handover(extract_24) is None

        resubmitted, msg = handover_svc.run_action(handover["id"], "重提交接")
        assert resubmitted is not None, msg
        assert resubmitted["status"] == "待加工"
        assert resubmitted["已完成框数"] == 10
        assert resubmitted["剩余待加工"] == 14

    def test_confirm_blocked_until_all_frames_done(self, extract_24):
        """剩余待办未清零时不能确认采收。"""
        handover_svc = service_for("honey_handover")
        handover, _ = handover_svc.create_entry({
            "关联采收批次": extract_24, "原蜜脾数量": 24,
            "交接工位": STATION_A, "接手工位": STATION_B,
            "已完成框数": 10,
        })
        done, msg = handover_svc.run_action(handover["id"], "确认采收")
        assert done is None
        assert "剩余待加工" in msg


def handover_summary(extract_id: int) -> dict:
    """直接调用路由同口径的汇总逻辑（避免引入 httpx 依赖）。"""
    from app.routers.handover import handover_summary as view
    return view(extract_id)
