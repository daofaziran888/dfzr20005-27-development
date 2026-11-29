"""在制采收交接查询接口：按采收批次汇总交接单与实际加工记录。

用于确认采收前后核对：原蜜脾数量、各工位实际处理设备与框数、
开工/停机/复机时段、累计完成量与剩余待办。
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException

from app.store import store

router = APIRouter(prefix="/api/honey-handover", tags=["在制采收交接"])


@router.get("/extract/{extract_id}")
def handover_summary(extract_id: int) -> dict:
    extract = store.find("honey_extract", extract_id)
    if extract is None:
        raise HTTPException(status_code=404, detail=f"采收批次 {extract_id} 不存在或已归档")

    total_frames = int(extract.get("蜜脾数量", 0) or 0)
    handovers = [
        dict(row) for row in store.rows("honey_handover")
        if int(row.get("关联采收批次", 0) or 0) == extract_id
    ]
    work_logs = [
        dict(row) for row in store.rows("honey_work_log")
        if int(row.get("关联采收批次", 0) or 0) == extract_id
    ]

    confirmed_frames = store.confirmed_frames(extract_id)
    by_equipment: dict[str, dict] = {}
    for log in work_logs:
        equipment = str(log.get("加工设备") or "")
        bucket = by_equipment.setdefault(equipment, {
            "加工设备": equipment,
            "处理框数": 0,
            "已确认框数": 0,
            "记录数": 0,
            "开工时间": "",
            "停机时间": "",
            "复机时间": "",
        })
        bucket["记录数"] += 1
        bucket["处理框数"] += int(log.get("处理框数", 0) or 0)
        if log.get("status") == "已确认":
            bucket["已确认框数"] += int(log.get("处理框数", 0) or 0)
        for time_field in ("开工时间", "停机时间", "复机时间"):
            if log.get(time_field):
                bucket[time_field] = log[time_field]

    active = store.active_handover(extract_id)
    return {
        "采收批次": extract_id,
        "原蜜脾数量": total_frames,
        "累计已确认框数": confirmed_frames,
        "剩余待加工": total_frames - confirmed_frames,
        "生效交接单": dict(active) if active else None,
        "交接单": handovers,
        "工位加工汇总": list(by_equipment.values()),
        "加工记录": work_logs,
    }
