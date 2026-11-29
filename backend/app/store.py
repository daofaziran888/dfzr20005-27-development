"""内存数据仓库：给每个业务模块准备一份可筛选、可流转的示例数据。

真实项目里这里会换成数据库访问层；当前实现只依赖标准库，保证克隆下来就能起。
"""
from __future__ import annotations

from typing import Any

from app.seed import SEED_ROWS


class Store:
    # 采收交接相关表允许在没有种子数据时自动建立。
    EXTRA_TABLES = ("honey_handover", "honey_work_log")

    def __init__(self) -> None:
        self._tables: dict[str, list[dict[str, Any]]] = {
            name: [dict(row) for row in rows] for name, rows in SEED_ROWS.items()
        }
        for name in self.EXTRA_TABLES:
            self._tables.setdefault(name, [])

    def module_names(self) -> list[str]:
        return sorted(self._tables)

    def rows(self, module: str) -> list[dict[str, Any]]:
        return self._tables.setdefault(module, [])

    def find(self, module: str, entry_id: int) -> dict[str, Any] | None:
        for row in self.rows(module):
            if int(row.get("id", 0)) == entry_id:
                return row
        return None

    def find_by_field(self, module: str, field: str, value: Any) -> list[dict[str, Any]]:
        """查找指定模块中字段匹配的所有记录。"""
        results = []
        for row in self.rows(module):
            if str(row.get(field, "")) == str(value):
                results.append(row)
        return results

    def exists(self, module: str, entry_id: int) -> bool:
        """检查记录是否存在且未被撤回。"""
        entry = self.find(module, entry_id)
        return entry is not None and entry.get("status") != "已撤回"

    def exists_confirmed(self, module: str, entry_id: int) -> bool:
        """检查记录是否存在且已确认。"""
        entry = self.find(module, entry_id)
        return entry is not None and entry.get("status") == "已确认"

    def get_confirmed_ids(self, module: str) -> set[int]:
        """获取模块中所有已确认记录的ID集合。"""
        return {
            int(row["id"]) for row in self.rows(module)
            if row.get("status") == "已确认"
        }

    def get_active_treatments(self, module: str, colony_id: int) -> list[dict[str, Any]]:
        """获取指定蜂群的有效病害防治记录（休药期内）。"""
        from datetime import date, datetime
        today = date.today()
        active = []
        for row in self.rows(module):
            if row.get("status") != "已确认":
                continue
            linked_colony = row.get("关联蜂群")
            if linked_colony is not None and int(linked_colony) != colony_id:
                continue
            withdrawal_str = row.get("休药期限")
            if withdrawal_str:
                try:
                    withdrawal_date = datetime.strptime(withdrawal_str, "%Y-%m-%d").date()
                    if withdrawal_date >= today:
                        active.append(row)
                except (ValueError, TypeError):
                    pass
        return active

    def overview(self) -> dict[str, object]:
        modules: list[dict[str, object]] = []
        for name in self.module_names():
            rows = self.rows(name)
            modules.append({
                "name": name,
                "created": len(rows),
                "pending": sum(1 for row in rows if row.get("pending")),
                "abnormal": sum(1 for row in rows if row.get("abnormal")),
            })
        cards = [
            {"label": "业务模块", "value": len(modules)},
            {"label": "今日新增", "value": sum(int(item["created"]) for item in modules)},
            {"label": "待处理", "value": sum(int(item["pending"]) for item in modules)},
            {"label": "异常量", "value": sum(int(item["abnormal"]) for item in modules)},
        ]
        return {"cards": cards, "modules": modules}

    def equipment_status(self, equipment: str) -> str | None:
        """查询指定采收工位（设备名称）当前运行状态：运行中/检修停用/None（未登记）。"""
        if not equipment:
            return None
        statuses = {
            str(row.get("设备状态"))
            for row in self.rows("equip_maint")
            if str(row.get("设备名称", "")) == str(equipment) and row.get("设备状态")
        }
        if "检修停用" in statuses:
            return "检修停用"
        if "运行中" in statuses:
            return "运行中"
        return None

    def active_handover(self, extract_id: int) -> dict[str, Any] | None:
        """采收批次当前生效（待加工/待重派，未撤回未完结）的在制采收交接单。"""
        for row in self.rows("honey_handover"):
            if int(row.get("关联采收批次", 0)) == extract_id and row.get("status") in ("待加工", "待重派"):
                return row
        return None

    def confirmed_frames(self, extract_id: int) -> int:
        """采收批次已确认采收的加工记录框数合计（跨工位累计）。"""
        total = 0
        for row in self.rows("honey_work_log"):
            if int(row.get("关联采收批次", 0)) == extract_id and row.get("status") == "已确认":
                total += int(row.get("处理框数", 0) or 0)
        return total

    def handover_completed_frames(self, extract_id: int) -> int:
        """交接单上登记的累计已完成框数（取历次交接快照的最大值）。

        交接单的已完成框数是累计快照，重办交接复用同一完成量，
        因此取最大值而不是求和，避免重提一次就翻倍。
        """
        completed = 0
        for row in self.rows("honey_handover"):
            if int(row.get("关联采收批次", 0)) == extract_id and row.get("status") != "已撤回":
                completed = max(completed, int(row.get("已完成框数", 0) or 0))
        return completed


store = Store()