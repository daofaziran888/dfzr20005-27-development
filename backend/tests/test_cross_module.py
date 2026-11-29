"""跨模块业务逻辑综合测试"""

import pytest
from app.store import store
from app.services import service_for
from app.services.cert_organic import CertOrganicService


class TestCrossModuleDataChain:
    """测试跨模块数据链完整性"""

    def test_colony_must_reference_valid_apiary(self):
        """蜂群创建时必须引用已存在且未被撤回的蜂场"""
        svc = service_for("colony")

        # 有效蜂场引用
        entry, missing = svc.create_entry({
            "蜂种品系": "测试蜂种", "群势框数": "10框", "蜂王年龄": "1龄",
            "关联蜂场": 1
        })
        assert entry is not None, f"应该成功创建，但缺少字段: {missing}"

        # 无效蜂场引用（不存在的ID）
        entry, missing = svc.create_entry({
            "蜂种品系": "测试蜂种", "群势框数": "10框", "蜂王年龄": "1龄",
            "关联蜂场": 99999
        })
        assert entry is None
        assert "99999" in missing[0]

    def test_migration_must_check_floral_period(self):
        """转场计划确认时必须检查目标蜜源的花期记录"""
        svc = service_for("migration")

        # 已确认的转场计划1 - 有花期记录
        entry = store.find("migration", 1)
        ok, msg = svc.validate_action(entry, "排定转场")
        assert ok, f"有花期记录的转场应该通过: {msg}"

        # 创建转场到不存在花期的蜜源
        entry_no_floral, _ = svc.create_entry({
            "出发蜂场": "测试蜂场", "目标蜜源": "无花期蜜源",
            "转运日期": "2026-12-01", "关联蜂场": 1, "关联蜂群": 1
        })
        ok, msg = svc.validate_action(entry_no_floral, "排定转场")
        assert not ok
        assert "暂无已确认的花期记录" in msg

    def test_disease_ctrl_blocks_honey_extract_during_withdrawal(self):
        """病害防治休药期内应阻止蜂蜜采收"""
        svc = service_for("honey_extract")

        # 蜂群1的休药期已过，可以采收
        entry1 = store.find("honey_extract", 1)
        ok, msg = svc.validate_action(entry1, "登记采收")
        assert ok, f"休药期已过的采收应该通过: {msg}"

        # 创建一个针对蜂群2的采收记录（休药期内）
        test_entry, _ = svc.create_entry({
            "采收日期": "2026-11-20", "蜜脾数量": 10, "含水率": "18%",
            "关联蜂群": 2, "关联蜂场": 1
        })
        ok, msg = svc.validate_action(test_entry, "登记采收")
        assert not ok
        assert "休药期内" in msg

    def test_processing_chain_extract_to_filter(self):
        """采收→过滤链：过滤必须引用已确认的采收批次"""
        filter_svc = service_for("filter_station")

        # 有效引用
        entry, missing = filter_svc.create_entry({
            "滤网目数": "200目", "过滤温度": "35°C", "过滤时长": "45min",
            "关联采收批次": 1
        })
        assert entry is not None, f"应该成功: {missing}"

        # 无效的采收批次引用
        entry, missing = filter_svc.create_entry({
            "滤网目数": "200目", "过滤温度": "35°C", "过滤时长": "45min",
            "关联采收批次": 99999
        })
        assert entry is None
        assert "99999" in missing[0]

    def test_processing_chain_filter_to_concentrate(self):
        """过滤→浓缩链：浓缩必须引用已存在的过滤记录"""
        conc_svc = service_for("concentrate")

        # 有效引用
        entry, _ = conc_svc.create_entry({
            "真空度设定": "-0.095MPa", "浓缩温度": "48°C", "蒸发水量": "10kg",
            "关联过滤记录": 1
        })
        assert entry is not None

        # 无效引用
        entry, missing = conc_svc.create_entry({
            "真空度设定": "-0.095MPa", "浓缩温度": "48°C", "蒸发水量": "10kg",
            "关联过滤记录": 99999
        })
        assert entry is None

    def test_processing_chain_concentrate_to_blending(self):
        """浓缩→调配链"""
        blend_svc = service_for("blending_honey")

        entry, _ = blend_svc.create_entry({
            "蜜源配比": "测试配比", "调配日期": "2026-11-20",
            "色泽评分": "9.0", "关联浓缩记录": 1
        })
        assert entry is not None

        entry, missing = blend_svc.create_entry({
            "蜜源配比": "测试配比", "调配日期": "2026-11-20",
            "色泽评分": "9.0", "关联浓缩记录": 99999
        })
        assert entry is None

    def test_processing_chain_blending_to_filling(self):
        """调配→灌装链"""
        fill_svc = service_for("filling_line")

        entry, _ = fill_svc.create_entry({
            "瓶型规格": "500g", "灌装量": "500g", "封口方式": "旋盖",
            "关联调配批次": 1
        })
        assert entry is not None

        entry, missing = fill_svc.create_entry({
            "瓶型规格": "500g", "灌装量": "500g", "封口方式": "旋盖",
            "关联调配批次": 99999
        })
        assert entry is None

    def test_filling_to_label_design(self):
        """灌装→标签审核链"""
        label_svc = service_for("label_design")

        entry, _ = label_svc.create_entry({
            "产品名称": "测试蜜", "配料表": "蜂蜜", "营养成分": "糖82g",
            "关联灌装批次": 1
        })
        assert entry is not None

        entry, missing = label_svc.create_entry({
            "产品名称": "测试蜜", "配料表": "蜂蜜", "营养成分": "糖82g",
            "关联灌装批次": 99999
        })
        assert entry is None

    def test_quality_lab_requires_labels(self):
        """质量检测必须在标签审核之后"""
        qc_svc = service_for("quality_lab")

        # 灌装批次1已有已确认标签，可以创建质量检测
        entry, _ = qc_svc.create_entry({
            "检测项目": "水分", "标准限值": "20%", "实测数值": "17%",
            "关联灌装批次": 1
        })
        assert entry is not None

        # 灌装批次99999没有标签
        entry, missing = qc_svc.create_entry({
            "检测项目": "水分", "标准限值": "20%", "实测数值": "17%",
            "关联灌装批次": 99999
        })
        assert entry is None

    def test_warehouse_requires_quality_passed(self):
        """成品仓库入库必须质量检测通过"""
        wh_svc = service_for("warehouse_honey")

        # 灌装批次1有已通过的质量检测
        entry, _ = wh_svc.create_entry({
            "入库温度": "22°C", "入库湿度": "55%", "存放区域": "A区",
            "关联灌装批次": 1
        })
        assert entry is not None

        # 确认时检查质量检测通过
        ok, msg = wh_svc.validate_action(entry, "登记入库")
        assert ok, f"有质检通过的入库应该通过: {msg}"

    def test_trace_honey_links_three_modules(self):
        """溯源记录关联蜂场、采收、灌装三个模块"""
        trace_svc = service_for("trace_honey")

        # 有效三模块关联
        entry, _ = trace_svc.create_entry({
            "关联蜂场": 1, "关联采收": 1, "关联灌装": 1
        })
        assert entry is not None
        # 应该自动生成了溯源编号
        assert entry["溯源编号"] == "TRAC-1-1-1"

        # 无效蜂场
        entry, missing = trace_svc.create_entry({
            "关联蜂场": 99999, "关联采收": 1, "关联灌装": 1
        })
        assert entry is None
        assert "99999" in missing[0]

    def test_shipment_checks_cert_organic(self):
        """发运前必须校验有机认证有效性"""
        svc = service_for("shipment_honey")

        # 蜂场1有有效有机认证
        entry1 = store.find("shipment_honey", 1)
        ok, msg = svc.validate_action(entry1, "确认发运")
        assert ok, f"有有效认证的发运应该通过: {msg}"

        # 创建关联不存在蜂场的发运 - create_entry 会先通过蜂场存在性检查，但确认时发现无注册认证
        entry_no_cert, _ = svc.create_entry({
            "收货客户": "测试客户", "物流方式": "快递", "发运日期": "2026-12-01",
            "关联蜂场": 3, "关联仓储记录": 1
        })
        # entry_no_cert 存在（蜂场3存在但草稿），但确认时应该因为有机认证或蜂场状态不通过
        if entry_no_cert is not None:
            ok, msg = svc.validate_action(entry_no_cert, "确认发运")
            assert not ok
        else:
            # 或者创建就被拒绝
            pass

    def test_customer_fb_links_to_trace(self):
        """客诉反馈关联溯源记录"""
        fb_svc = service_for("customer_fb")

        entry, _ = fb_svc.create_entry({
            "客诉内容": "测试投诉", "涉及批次": "TRAC-1-1-1",
            "处理进展": "调查中", "关联溯源": 1
        })
        assert entry is not None

        entry, missing = fb_svc.create_entry({
            "客诉内容": "测试投诉", "涉及批次": "TRAC-1-1-1",
            "处理进展": "调查中", "关联溯源": 99999
        })
        assert entry is None

    def test_equip_maint_references_apiary(self):
        """设备维护关联蜂场"""
        em_svc = service_for("equip_maint")

        entry, _ = em_svc.create_entry({
            "设备名称": "测试设备", "保养项目": "检修", "保养周期": "每月",
            "关联蜂场": 1
        })
        assert entry is not None


class TestStatusTransitions:
    """测试状态转换规则"""

    def test_basic_status_flow(self):
        """基本状态流转：草稿→待确认→已确认→已撤回"""
        svc = service_for("apiary_site")

        entry, _ = svc.create_entry({
            "地理位置": "测试", "蜜源植被": "测试", "通风朝向": "测试"
        })
        assert entry is not None
        assert entry["status"] == "草稿"

        # 提交确认
        entry2, msg = svc.run_action(entry["id"], "提交确认")
        assert entry2 is not None
        assert entry2["status"] == "待确认"
        assert entry2["pending"] is True

        # 确认
        entry3, msg = svc.run_action(entry["id"], "登记蜂场")
        assert entry3 is not None
        assert entry3["status"] == "已确认"

        # 撤回
        entry4, msg = svc.run_action(entry["id"], "撤回记录")
        assert entry4 is not None
        assert entry4["status"] == "已撤回"

    def test_cannot_confirm_colony_without_confirmed_apiary(self):
        """蜂群确认时必须检查关联蜂场是否已确认"""
        svc = service_for("colony")

        # 创建挂靠在草稿蜂场(3)下的蜂群
        entry, _ = svc.create_entry({
            "蜂种品系": "测试", "群势框数": "10框", "蜂王年龄": "1龄",
            "关联蜂场": 3
        })
        assert entry is not None

        # 尝试确认 - 蜂场3是草稿状态
        entry2, msg = svc.run_action(entry["id"], "登记蜂群")
        assert entry2 is None
        assert "未确认" in msg

    def test_cannot_confirm_migration_without_confirmed_colony(self):
        """转场确认时必须检查蜂群是否已确认"""
        svc = service_for("migration")

        # 蜂群4是草稿，属于蜂场3，所以关联蜂场应为3
        entry, _ = svc.create_entry({
            "出发蜂场": "测试", "目标蜜源": "洋槐", "转运日期": "2026-12-01",
            "关联蜂场": 3, "关联蜂群": 4
        })
        assert entry is not None

        entry2, msg = svc.run_action(entry["id"], "排定转场")
        assert entry2 is None
        assert "未确认" in msg


class TestBusinessRules:
    """测试业务规则验证"""

    def test_withdrawal_period_blocking(self):
        """休药期阻止采收的完整流程"""
        extract_svc = service_for("honey_extract")

        # 创建针对蜂群2(有活跃休药期)的采收
        entry, _ = extract_svc.create_entry({
            "采收日期": "2026-11-20", "蜜脾数量": 10, "含水率": "18%",
            "关联蜂群": 2, "关联蜂场": 1
        })

        # 提交确认应该失败
        entry2, msg = extract_svc.run_action(entry["id"], "提交确认")
        assert entry2 is None
        assert "休药期" in msg

    def test_cert_organic_validity_check(self):
        """有机认证有效期检查"""
        cert_svc = CertOrganicService()

        # 蜂场1有有效认证
        valid, msg = cert_svc.check_cert_valid(1)
        assert valid, f"有效认证应该通过: {msg}"

        # 蜂场1有对应产品认证
        valid, msg = cert_svc.check_cert_valid(1, "太行山洋槐蜂蜜")
        assert valid, f"产品认证应该通过: {msg}"

        # 蜂场99999无认证
        valid, msg = cert_svc.check_cert_valid(99999)
        assert not valid
        assert "未找到有效的有机认证" in msg

    def test_quality_lab_block_on_missing_labels(self):
        """质量检测确认时检查标签是否已审核"""
        # 创建一个新的灌装批次无标签的
        fill_svc = service_for("filling_line")
        fill_entry, _ = fill_svc.create_entry({
            "瓶型规格": "测试", "灌装量": "500g", "封口方式": "旋盖",
            "关联调配批次": 1
        })

        # 确认灌装
        fill_entry, _ = fill_svc.run_action(fill_entry["id"], "确认灌装")

        # 现在创建质量检测，灌装批次无标签
        qc_svc = service_for("quality_lab")
        qc_entry, missing = qc_svc.create_entry({
            "检测项目": "水分", "标准限值": "20%", "实测数值": "17%",
            "关联灌装批次": fill_entry["id"]
        })
        # 创建时检查标签是否存在
        assert qc_entry is None
        assert "尚未提交标签审核" in missing[0]


    def test_colony_apiary_consistency_in_migration(self):
        """转场计划中蜂群的关联蜂场必须与转场计划的蜂场一致"""
        svc = service_for("migration")

        # 蜂群1属于蜂场1，创建引用蜂场2的转场
        entry, missing = svc.create_entry({
            "出发蜂场": "测试", "目标蜜源": "洋槐", "转运日期": "2026-12-01",
            "关联蜂场": 2, "关联蜂群": 1
        })
        assert entry is None
        assert "不属于蜂场" in missing[0]


class TestSeedDataIntegrity:
    """测试种子数据的完整性和业务链一致性"""

    def test_two_complete_business_chains_exist(self):
        """验证存在两条完整业务链"""
        # 链条A: apiary 1 → colony 1 → floral 1 → migration 1 → extract 1 → filter 1 → concentrate 1 → blend 1 → fill 1 → label 1 → qc 1 → warehouse 1 → trace 1 → cert 1 → shipment 1
        apiary = store.find("apiary_site", 1)
        assert apiary is not None and apiary["status"] == "已确认"

        colony = store.find("colony", 1)
        assert colony is not None and colony["status"] == "已确认"
        assert colony["关联蜂场"] == 1

        migration = store.find("migration", 1)
        assert migration is not None and migration["status"] == "已确认"

        extract = store.find("honey_extract", 1)
        assert extract is not None and extract["关联蜂群"] == 1

        filter_rec = store.find("filter_station", 1)
        assert filter_rec is not None and filter_rec["关联采收批次"] == 1

        concentrate = store.find("concentrate", 1)
        assert concentrate is not None and concentrate["关联过滤记录"] == 1

        blend = store.find("blending_honey", 1)
        assert blend is not None and blend["关联浓缩记录"] == 1

        fill = store.find("filling_line", 1)
        assert fill is not None and fill["关联调配批次"] == 1

        label = store.find("label_design", 1)
        assert label is not None and label["关联灌装批次"] == 1

        qc = store.find("quality_lab", 1)
        assert qc is not None and qc["关联灌装批次"] == 1

        wh = store.find("warehouse_honey", 1)
        assert wh is not None and wh["关联灌装批次"] == 1

        trace = store.find("trace_honey", 1)
        assert trace is not None
        assert trace["关联蜂场"] == 1 and trace["关联采收"] == 1 and trace["关联灌装"] == 1

        cert = store.find("cert_organic", 1)
        assert cert is not None and cert["关联蜂场"] == 1

        shipment = store.find("shipment_honey", 1)
        assert shipment is not None and shipment["关联蜂场"] == 1

    def test_disease_withdrawal_period_correct(self):
        """病害休药期数据正确：蜂群2的休药期覆盖当前日期"""
        from datetime import date, datetime
        today = date.today()
        disease = store.find("disease_ctrl", 2)
        withdrawal = datetime.strptime(disease["休药期限"], "%Y-%m-%d").date()
        assert withdrawal >= today, f"休药期应覆盖今日: {withdrawal} >= {today}"
        assert disease["abnormal"] is True

    def test_active_treatments_detection(self):
        """活跃病害防治检测"""
        active = store.get_active_treatments("disease_ctrl", 2)
        assert len(active) == 1
        assert active[0]["id"] == 2

        # 蜂群1无活跃治疗
        active = store.get_active_treatments("disease_ctrl", 1)
        assert len(active) == 0

    def test_all_modules_have_seed_data(self):
        """所有20个模块都有种子数据"""
        all_modules = [
            "apiary_site", "colony", "migration", "floral_period",
            "disease_ctrl", "honey_extract", "filter_station", "concentrate",
            "blending_honey", "filling_line", "label_design", "quality_lab",
            "warehouse_honey", "trace_honey", "cert_organic", "shipment_honey",
            "customer_fb", "equip_maint", "honey_handover", "honey_work_log"
        ]
        for module in all_modules:
            rows = store.rows(module)
            assert len(rows) > 0, f"模块 {module} 缺少种子数据"