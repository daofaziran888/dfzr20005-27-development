"""设备维护领域服务：管理蜂场加工设备的保养维护记录，关联蜂场。

在维护单据原有生命周期（草稿→待确认→已确认→已撤回）之外，
再维护一条采收工位的运行态流转：开工 → 停机（检修停用）→ 复机。
当班采收工位被登记检修停用后，采收侧禁止在该工位开新采收或开工，
直到复机恢复为运行中。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.services.base import BaseModuleService
from app.store import store

# 设备运行态：运行中 / 检修停用
EQUIPMENT_RUNNING = "运行中"
EQUIPMENT_STOPPED = "检修停用"


class EquipMaintService(BaseModuleService):
    MODULE = "equip_maint"
    ENTITY = "维护记录"
    OPERATION_TERM = "登记维护"
    LIST_FIELDS = ["设备名称", "保养项目", "保养周期", "执行日期", "关联蜂场", "设备状态", "开工时间", "停机时间", "复机时间", "登记编号", "负责人", "生效版本", "备注说明"]
    REQUIRED_FIELDS = ["设备名称", "保养项目", "保养周期", "关联蜂场"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"登记维护": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]
    # 设备运行态动作：不改变维护单据状态，只更新设备状态与时段时间戳。
    EQUIPMENT_ACTIONS = {"开工", "停机", "复机"}

    def validate_create(self, values: dict[str, Any]) -> tuple[bool, str]:
        apiary_id = values.get("关联蜂场")
        if apiary_id is not None:
            try:
                aid = int(apiary_id)
            except (ValueError, TypeError):
                return False, f"关联蜂场 ID 无效：{apiary_id}"
            if not store.exists("apiary_site", aid):
                return False, f"关联蜂场 {aid} 不存在或已被撤回"
        return True, ""

    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        entry, missing = super().create_entry(values)
        if entry is not None:
            # 新登记的设备默认未开工，设备状态留空，待执行开工后进入运行中。
            entry.setdefault("设备状态", "")
            entry.setdefault("开工时间", "")
            entry.setdefault("停机时间", "")
            entry.setdefault("复机时间", "")
        return entry, missing

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        if action not in self.EQUIPMENT_ACTIONS:
            return super().run_action(entry_id, action)

        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if entry.get("status") == "已撤回":
            return None, f"{self.ENTITY} {entry_id} 已撤回，不能执行{action}"

        current = entry.get("设备状态") or ""
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        if action == "开工":
            if current == EQUIPMENT_STOPPED:
                return None, f"设备「{entry.get('设备名称')}」处于检修停用，复机前不得开工"
            if current == EQUIPMENT_RUNNING:
                return None, f"设备「{entry.get('设备名称')}」已在运行中，无需重复开工"
            entry["设备状态"] = EQUIPMENT_RUNNING
            entry["开工时间"] = now
        elif action == "停机":
            if current != EQUIPMENT_RUNNING:
                return None, f"设备「{entry.get('设备名称')}」当前未开工，不能停机"
            entry["设备状态"] = EQUIPMENT_STOPPED
            entry["停机时间"] = now
        else:  # 复机
            if current != EQUIPMENT_STOPPED:
                return None, f"设备「{entry.get('设备名称')}」不在检修停用状态，不能复机"
            entry["设备状态"] = EQUIPMENT_RUNNING
            entry["复机时间"] = now
            entry["停机时间"] = entry.get("停机时间", "")
        entry["abnormal"] = entry["设备状态"] == EQUIPMENT_STOPPED
        return entry, f"{self.ENTITY}已{action}"

    def validate_action(self, entry: dict[str, Any], action: str) -> tuple[bool, str]:
        if action == "登记维护":
            apiary_id = entry.get("关联蜂场")
            if apiary_id is not None:
                try:
                    aid = int(apiary_id)
                except (ValueError, TypeError):
                    return False, f"关联蜂场 ID 无效：{apiary_id}"
                if not store.exists_confirmed("apiary_site", aid):
                    return False, f"关联蜂场 {aid} 未确认，请先确认蜂场后再登记设备维护"
        return True, ""
