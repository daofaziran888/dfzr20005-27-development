"""在制采收交接单领域服务。

采收工位被检修停用后，当班未加工完的蜜脾通过在制采收交接单转给接手工位，
并与蜂蜜采收批次绑定。交接单负责核对：

- 原蜜脾数量、累计已完成框数和剩余待加工框数；
- 跨工位累计完成量不得超过原蜜脾数量；
- 重办交接只是重派未加工蜜脾，不增加已完成框数；
- 接手设备无法开工（检修停用）时，未加工蜜脾从待加工转为待重派；
- 设备复机后可重提原交接单，已完成量按实际工位与时段回查。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.services.base import BaseModuleService
from app.store import store

HANDOVER_PENDING = "待加工"
HANDOVER_REDISPATCH = "待重派"
HANDOVER_DONE = "已完结"
HANDOVER_WITHDRAWN = "已撤回"


class HoneyHandoverService(BaseModuleService):
    MODULE = "honey_handover"
    ENTITY = "在制采收交接单"
    OPERATION_TERM = "登记交接"
    LIST_FIELDS = [
        "交接单号", "关联采收批次", "原蜜脾数量", "交接工位", "接手工位",
        "已完成框数", "交接框数", "剩余待加工", "交接时间", "登记编号",
        "负责人", "生效版本", "备注说明",
    ]
    REQUIRED_FIELDS = ["关联采收批次", "原蜜脾数量", "交接工位", "接手工位", "已完成框数"]
    STATUS_ORDER = [HANDOVER_PENDING, HANDOVER_REDISPATCH, HANDOVER_DONE, HANDOVER_WITHDRAWN]
    ACTION_RULES = {
        "登记交接": HANDOVER_PENDING,
        "改派待重派": HANDOVER_REDISPATCH,
        "重提交接": HANDOVER_PENDING,
        "确认采收": HANDOVER_DONE,
        "撤回记录": HANDOVER_WITHDRAWN,
    }
    NEGATIVE_ACTIONS = ["改派待重派", "撤回记录"]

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
        total_frames, err = self._to_int(values.get("原蜜脾数量"), "原蜜脾数量")
        if err:
            return None, [err]
        done_frames, err = self._to_int(values.get("已完成框数"), "已完成框数")
        if err:
            return None, [err]
        if total_frames <= 0:
            return None, ["原蜜脾数量必须大于 0"]
        if done_frames < 0:
            return None, ["已完成框数不能为负数"]

        extract = store.find("honey_extract", extract_id) if extract_id is not None else None
        if extract is None:
            return None, [f"关联采收批次 {extract_id} 不存在或已归档"]
        registered = int(extract.get("蜜脾数量", 0) or 0)
        if total_frames != registered:
            return None, [f"原蜜脾数量 {total_frames} 与采收批次登记的蜜脾数量 {registered} 不一致"]

        # 同一采收批次同时只保留一份生效交接单；重办请对原单执行「重提交接」。
        active = store.active_handover(extract_id)
        if active is not None:
            return None, [
                f"采收批次 {extract_id} 已有生效交接单 {active['id']}（{active.get('交接单号', '')}），"
                "请重提原交接或先撤回/完结，不要重复签出"
            ]

        # 累计完成量不能超过原蜜脾数量。已完成框数是跨工位累计快照，
        # 重办交接只复用同一完成量：下限取「历史最大快照 / 已确认加工记录」的大值，
        # 即使交接单撤回，已加工凭据（采收加工记录）仍然有效，不得冲减。
        confirmed = store.confirmed_frames(extract_id)
        prior_completed = store.handover_completed_frames(extract_id)
        floor = max(confirmed, prior_completed)
        if done_frames < floor:
            return None, [
                f"已完成框数不能少于已加工凭据的 {floor} 框"
                "（含已确认加工记录与历次交接登记），重办交接不冲减已完成框数"
            ]
        if done_frames > total_frames or confirmed > total_frames:
            return None, [
                f"分到两个工位的累计完成量不能超过原蜜脾数量 {total_frames} 框"
            ]

        remaining = total_frames - done_frames
        values["剩余待加工"] = remaining
        values["交接框数"] = remaining
        if not values.get("交接时间"):
            values["交接时间"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        if not values.get("交接单号"):
            seq = len(store.rows(self.MODULE)) + 1
            values["交接单号"] = f"HAND-{extract_id}-{seq:03d}"
        if not values.get("登记编号"):
            values["登记编号"] = (
                f"HAND-{datetime.now().year}-{len(store.rows(self.MODULE)) + 1:03d}"
            )

        entry, missing = super().create_entry(values)
        if entry is not None:
            entry["pending"] = True
            entry["abnormal"] = False
        return entry, missing

    def validate_action(self, entry: dict[str, Any], action: str) -> tuple[bool, str]:
        status = entry.get("status")
        extract_id = int(entry.get("关联采收批次", 0) or 0)

        if action == "登记交接":
            return True, ""

        if action == "改派待重派":
            if status != HANDOVER_PENDING:
                return False, f"仅待加工的交接单可改派，当前状态为{status}"
            target = entry.get("接手工位")
            if store.equipment_status(target) != "检修停用":
                return False, f"接手设备「{target}」当前可以开工，无需改派待重派"
            return True, ""

        if action == "重提交接":
            if status not in (HANDOVER_REDISPATCH, HANDOVER_WITHDRAWN):
                return False, f"仅待重派或已撤回的交接单可重提，当前状态为{status}"
            # 重办交接不增加已完成框数：以已确认加工记录回查实际完成量。
            confirmed = store.confirmed_frames(extract_id)
            total = int(entry.get("原蜜脾数量", 0) or 0)
            if confirmed > total:
                return False, f"已确认加工 {confirmed} 框超过原蜜脾数量 {total} 框"
            return True, ""

        if action == "确认采收":
            if status not in (HANDOVER_PENDING, HANDOVER_REDISPATCH):
                return False, f"当前状态为{status}，不能确认采收"
            total = int(entry.get("原蜜脾数量", 0) or 0)
            confirmed = store.confirmed_frames(extract_id)
            if confirmed != total:
                return False, (
                    f"已确认加工 {confirmed} 框，剩余待加工 {total - confirmed} 框，"
                    "全部加工完成后才能确认采收"
                )
            return True, ""

        if action == "撤回记录":
            if status == HANDOVER_DONE:
                return False, "已完结的交接单不能撤回"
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

        extract_id = int(entry.get("关联采收批次", 0) or 0)
        if action == "重提交接":
            # 重办交接复用同一份在制采收：按实际加工记录回写完成量，不新增已完成框数。
            confirmed = store.confirmed_frames(extract_id)
            total = int(entry.get("原蜜脾数量", 0) or 0)
            entry["已完成框数"] = confirmed
            entry["交接框数"] = total - confirmed
            entry["剩余待加工"] = total - confirmed
            entry["交接时间"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        elif action == "确认采收":
            entry["剩余待加工"] = 0
            entry["交接框数"] = 0

        entry["status"] = target
        entry["pending"] = target in (HANDOVER_PENDING, HANDOVER_REDISPATCH)
        entry["abnormal"] = action in self.NEGATIVE_ACTIONS
        return entry, f"{self.ENTITY}已{action}"
