"""采收加工记录领域服务。

记录每个采收工位实际加工的设备、框数与开工/停机/复机时段，
并把实际处理设备和框数与在制采收交接单关联，确认采收后可按记录
回查前后工位、每台机器的加工量和剩余待办。

约束：
- 检修停用中的工位不得开工或登记新采收；
- 单条及跨工位累计处理框数不得超过采收批次原蜜脾数量；
- 只有交接单接手工位才能登记后续加工，原工位凭据保留可回查；
- 确认采收时全部蜜脾加工完毕且交接单剩余待办清零。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.services.base import BaseModuleService
from app.services.equip_maint import EQUIPMENT_STOPPED
from app.store import store

LOG_DRAFT = "草稿"
LOG_RUNNING = "加工中"
LOG_CONFIRMED = "已确认"
LOG_WITHDRAWN = "已撤回"


class HoneyWorkLogService(BaseModuleService):
    MODULE = "honey_work_log"
    ENTITY = "采收加工记录"
    OPERATION_TERM = "登记加工"
    LIST_FIELDS = [
        "记录编号", "关联采收批次", "关联交接单", "加工设备", "处理框数",
        "设备状态", "开工时间", "停机时间", "复机时间", "登记编号",
        "负责人", "生效版本", "备注说明",
    ]
    REQUIRED_FIELDS = ["关联采收批次", "加工设备", "处理框数"]
    STATUS_ORDER = [LOG_DRAFT, LOG_RUNNING, LOG_CONFIRMED, LOG_WITHDRAWN]
    ACTION_RULES = {
        "开工": LOG_RUNNING,
        "停机": LOG_RUNNING,
        "复机": LOG_RUNNING,
        "确认采收": LOG_CONFIRMED,
        "撤回记录": LOG_WITHDRAWN,
    }
    NEGATIVE_ACTIONS = ["停机", "撤回记录"]

    @staticmethod
    def _to_int(value: Any, field: str) -> tuple[int | None, str]:
        try:
            return int(value), ""
        except (ValueError, TypeError):
            return None, f"{field}必须是整数框数，收到：{value}"

    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        values = dict(values)
        extract_id, err = self._to_int(values.get("关联采收批次"), "关联采收批次")
        if err:
            return None, [err]
        frames, err = self._to_int(values.get("处理框数"), "处理框数")
        if err:
            return None, [err]
        if frames is None or frames <= 0:
            return None, ["处理框数必须大于 0"]

        extract = store.find("honey_extract", extract_id) if extract_id is not None else None
        if extract is None:
            return None, [f"关联采收批次 {extract_id} 不存在或已归档"]
        total = int(extract.get("蜜脾数量", 0) or 0)

        equipment = str(values.get("加工设备") or "").strip()
        if not equipment:
            return None, ["加工设备不能为空"]

        handover = store.active_handover(extract_id)
        handover_id = values.get("关联交接单")
        if handover is not None:
            if handover_id in (None, ""):
                handover_id = handover["id"]
            if int(handover_id) != int(handover["id"]):
                return None, [f"采收批次 {extract_id} 当前生效交接单为 {handover['id']}，请关联该交接单"]
            if handover.get("status") == "待重派":
                return None, [
                    f"交接单 {handover['id']} 处于待重派，接手设备无法开工，"
                    "未加工蜜脾需重派后再登记加工"
                ]
            allowed = {str(handover.get("交接工位")), str(handover.get("接手工位"))}
            if equipment not in allowed:
                return None, [
                    f"设备「{equipment}」不在交接单 {handover['id']} 的交接/接手工位范围内"
                ]
        values["关联交接单"] = handover_id

        # 停用生效后不得在检修中的工位开新采收（待重派判定优先于停用拦截）。
        if store.equipment_status(equipment) == EQUIPMENT_STOPPED:
            return None, [f"设备「{equipment}」处于检修停用，复机前不得开工或登记新采收"]

        # 跨工位累计完成量不得超过原蜜脾数量。
        confirmed = store.confirmed_frames(extract_id)
        if confirmed + frames > total:
            return None, [
                f"本次加工 {frames} 框后累计 {confirmed + frames} 框，"
                f"超过采收批次原蜜脾数量 {total} 框"
            ]

        if not values.get("记录编号"):
            seq = len(store.rows(self.MODULE)) + 1
            values["记录编号"] = f"WORK-{extract_id}-{seq:03d}"
        if not values.get("登记编号"):
            values["登记编号"] = (
                f"WORK-{datetime.now().year}-{len(store.rows(self.MODULE)) + 1:03d}"
            )
        values.setdefault("设备状态", "")
        values.setdefault("开工时间", "")
        values.setdefault("停机时间", "")
        values.setdefault("复机时间", "")

        entry, missing = super().create_entry(values)
        return entry, missing

    def validate_action(self, entry: dict[str, Any], action: str) -> tuple[bool, str]:
        status = entry.get("status")
        equipment = entry.get("加工设备")

        if action == "开工":
            if status == LOG_RUNNING:
                return False, "该加工记录已在加工中，无需重复开工"
            if status == LOG_CONFIRMED:
                return False, "已确认采收的加工记录不能再开工"
            if store.equipment_status(equipment) == EQUIPMENT_STOPPED:
                return False, f"设备「{equipment}」处于检修停用，复机前不得开工"
            return True, ""

        if action == "停机":
            if status != LOG_RUNNING:
                return False, "仅加工中的记录可以停机"
            return True, ""

        if action == "复机":
            if status != LOG_RUNNING:
                return False, "仅加工中（含停机）的记录可以复机"
            if store.equipment_status(equipment) == EQUIPMENT_STOPPED:
                return False, f"设备「{equipment}」仍处于检修停用，请先在设备维护中复机"
            return True, ""

        if action == "确认采收":
            if status not in (LOG_DRAFT, LOG_RUNNING):
                return False, f"当前状态为{status}，不能确认采收"
            extract_id = int(entry.get("关联采收批次", 0) or 0)
            extract = store.find("honey_extract", extract_id)
            total = int(extract.get("蜜脾数量", 0) or 0) if extract else 0
            confirmed_before = store.confirmed_frames(extract_id)
            frames = int(entry.get("处理框数", 0) or 0)
            if confirmed_before + frames > total:
                return False, (
                    f"确认后累计加工 {confirmed_before + frames} 框，"
                    f"超过原蜜脾数量 {total} 框"
                )
            return True, ""

        if action == "撤回记录":
            if status == LOG_CONFIRMED:
                return False, "已确认采收的加工记录不能撤回"
            return True, ""

        return False, f"动作「{action}」不属于{self.MODULE}可执行范围"

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        target = self.ACTION_RULES.get(action)
        if target is None:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"

        ok, msg = self.validate_action(entry, action)
        if not ok:
            return None, msg

        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        if action == "开工":
            entry["设备状态"] = "运行中"
            entry["开工时间"] = now
        elif action == "停机":
            entry["设备状态"] = EQUIPMENT_STOPPED
            entry["停机时间"] = now
        elif action == "复机":
            entry["设备状态"] = "运行中"
            entry["复机时间"] = now
        elif action == "确认采收":
            entry["设备状态"] = "运行中"

        entry["status"] = target
        entry["pending"] = target in (LOG_DRAFT, LOG_RUNNING)
        entry["abnormal"] = action in self.NEGATIVE_ACTIONS
        return entry, f"{self.ENTITY}已{action}"
