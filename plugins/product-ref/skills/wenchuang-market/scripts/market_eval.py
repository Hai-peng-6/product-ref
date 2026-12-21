#!/usr/bin/env python3
"""
文创工程工作室 · 市场可行性分级与单位经济测算工具（纯标准库，离线可运行）
支持子命令：
  benchmark  检索中国全品类文创18大核心赛道基准与成本/MOQ参考
  rank       按五维加权模型对候选产品清单打分、划分 S/A/B/C/D 梯队并触发合规/滞销预警
             （09-2：缺项严禁默认补 70 分，证据不足暂不排名；关键词按上下文复核防误判）
  profit     核算单品毛利、单位贡献、真实净利与盈亏平衡销量（BEP）
  bom        按版本化 BOM、多批量（含首批与补单防重复摊销）核算成本与单位经济（10-1/10-2）
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from typing import Any

BENCHMARKS: list[dict[str, Any]] = [
    {"id": "M01", "tier": "S", "score": 95, "track": "立体互动/开合/滑动冰箱贴", "keywords": ["冰箱贴", "开合", "滑动", "多层", "木刻"], "apps": "小红书+抖音+景区", "moq": "300-500个", "cost": "¥8-22", "price": "¥49-168", "margin": "65%-80%", "fixed_fee": "开模¥1,500-8,000", "tip": "靠立体机关+催泪在地文案防24h抄袭"},
    {"id": "M02", "tier": "S", "score": 94, "track": "搪胶毛绒/情绪包搭子/爆款娃衣", "keywords": ["毛绒", "搪胶", "玩偶", "娃衣", "挂偶", "包搭子"], "apps": "小红书+B站+闲鱼", "moq": "娃衣50-100套 / 毛绒200-500只", "cost": "娃衣¥7-16 / 毛绒¥14-38", "price": "¥45-199", "margin": "60%-78%", "fixed_fee": "打版¥300-1,500", "tip": "新手优先切通用国风娃衣，原创毛绒走拼团预售"},
    {"id": "M03", "tier": "S", "score": 92, "track": "寺庙/道系/新中式祈福轻饰品", "keywords": ["香囊", "福包", "祈福", "平安符", "手串", "星门", "宋锦"], "apps": "小红书+抖音直播+景区", "moq": "100-300件", "cost": "织锦¥5-7 / 宋锦¥10-22", "price": "¥39-168", "margin": "70%-85%", "fixed_fee": "版费¥200-800", "tip": "主袋通用+替换黄铜文案牌低成本裂变多SKU"},
    {"id": "M04", "tier": "A", "score": 88, "track": "宋锦/漂漆漆扇等轻非遗生活品", "keywords": ["非遗", "宋锦", "漆扇", "漂漆", "绒花", "发簪", "口金包"], "apps": "小红书+抖音", "moq": "50-300件", "cost": "¥6-25", "price": "¥38-198", "margin": "65%-80%", "fixed_fee": "版费¥200-800", "tip": "支持DIY材料包+手作孤品成品双线变现"},
    {"id": "M05", "tier": "A", "score": 87, "track": "高工艺国风/二次元谷子", "keywords": ["谷子", "立牌", "悬浮", "流沙", "吧唧", "徽章", "胶片", "透卡"], "apps": "B站+小红书+闲鱼", "moq": "30-100件", "cost": "¥1.5-9", "price": "¥15-68", "margin": "70%-85%", "fixed_fee": "¥0-500", "tip": "MOQ最低适合测款，必加悬浮/流沙/镭射工艺"},
    {"id": "M06", "tier": "A", "score": 86, "track": "舌尖打卡文创（雪糕/瓶盖水/咖啡）", "keywords": ["雪糕", "冰糕", "矿泉水", "饮用水", "瓶盖", "咖啡", "糕点", "曲奇"], "apps": "抖音团购+小红书+景区", "moq": "雪糕500支 / 水2万瓶+", "cost": "雪糕¥6.5/支(不含冷链)", "price": "¥10-38", "margin": "45%-60%", "fixed_fee": "雪糕模¥2,000+", "tip": "强绑定景区客流，须核验食品SC资质与保质期"},
    {"id": "M07", "tier": "A", "score": 85, "track": "集章经济与3D立体纸雕便签", "keywords": ["集章", "通关文牒", "镂空本", "纸雕便签", "手账"], "apps": "小红书+淘宝+景区", "moq": "100-500本", "cost": "简装¥1-1.5 / 精装¥6-16", "price": "¥28-128", "margin": "65%-80%", "fixed_fee": "版费/刀模¥300-800", "tip": "集章册必须≥160g防渗墨+180°平摊"},
    {"id": "M08", "tier": "A", "score": 83, "track": "动态光影（走马灯/纸雕灯）与香薰", "keywords": ["走马灯", "纸雕灯", "小夜灯", "夜灯", "香薰", "车载"], "apps": "抖音+小红书+天猫", "moq": "180-500台", "cost": "亚克力灯¥8-25 / 走马灯¥25-55", "price": "¥79-198", "margin": "55%-75%", "fixed_fee": "刀模¥300-800; 3C¥8k-25k", "tip": "关灯实拍极具爆发力，严控静音马达与3C合规"},
    {"id": "M09", "tier": "B", "score": 81, "track": "轻科技融合（NFC音频/AR/AI伴偶）", "keywords": ["NFC", "音频卡", "AR", "AI", "智能", "芯片"], "apps": "B站+小红书+联名", "moq": "200-1,000套", "cost": "NFC白卡¥0.3-1.07+写码", "price": "¥68-299", "margin": "60%-75%", "fixed_fee": "写码/托管开发", "tip": "须官方稳定域名托管防失效，切忌做成伪需求"},
    {"id": "M10", "tier": "B", "score": 78, "track": "立体微缩积木与考古解谜盲盒", "keywords": ["积木", "考古", "解谜", "拼装"], "apps": "天猫+B站+研学", "moq": "公版100 / 异形2,000", "cost": "公版¥5-10 / 异形¥15-42", "price": "¥69-299", "margin": "55%-70%", "fixed_fee": "注塑开模¥3,000-50,000", "tip": "开模跨度大，须凭3D图询价并在合同明确模具归属"},
    {"id": "M11", "tier": "B", "score": 76, "track": "地域茶礼与非遗高端伴手礼盒", "keywords": ["茶", "青砖茶", "茶砖", "礼盒", "伴手礼"], "apps": "政企B2B+天猫礼赠", "moq": "200-500盒", "cost": "礼盒¥10-25+内容物", "price": "¥198-598", "margin": "50%-68%", "fixed_fee": "压模/礼盒刀模¥1,000-5,000", "tip": "主攻政企团购，C端配独立小泡防“买椟还珠”"},
    {"id": "M12", "tier": "B", "score": 74, "track": "功能金属文具（滑轨尺）与纪念币", "keywords": ["滑轨尺", "金属尺", "书签", "纪念币", "黄铜"], "apps": "研学+景区自助机", "moq": "500-1,000件", "cost": "滑尺¥1.1-5 / 币¥4-12", "price": "¥28-88", "margin": "65%-78%", "fixed_fee": "开模¥500-1,500", "tip": "耐存放不过季，适合研学礼包与景区自助币机"},
    {"id": "M13", "tier": "B", "score": 72, "track": "实用轻量化陶瓷杯具与真瓷贴", "keywords": ["陶瓷", "马克杯", "茶具", "杯子", "真瓷"], "apps": "天猫+小红书+景区", "moq": "200-1,000件", "cost": "瓷贴¥2.3-3.3 / 杯¥15-45", "price": "¥38-168", "margin": "50%-70%", "fixed_fee": "开模¥500-2,000", "tip": "定价必须计提5%-10%破损率与防碎包材费"},
    {"id": "M14", "tier": "C", "score": 71, "track": "中高端万年历音乐盒与树脂声光灯", "keywords": ["音乐盒", "万年历", "树脂夜灯", "声光"], "apps": "B2B礼赠+预售众筹", "moq": "300-2,000台", "cost": "树脂灯¥15-40+开模", "price": "¥168-398", "margin": "50%-65%", "fixed_fee": "开模¥5,000-50,000", "tip": "高模具高客单低复购，宜单款预售测试再扩产"},
    {"id": "M15", "tier": "C", "score": 65, "track": "常规印刷帆布袋/托特包/无纺布袋", "keywords": ["帆布袋", "托特包", "无纺布", "手提袋"], "apps": "满赠/捆绑搭售", "moq": "100-500个", "cost": "¥6-18", "price": "¥29-58", "margin": "50%-65%", "fixed_fee": "制版¥100-300", "tip": "行业滞销重灾区，宜改“买毛绒换购/满额赠”"},
    {"id": "M16", "tier": "C", "score": 63, "track": "普通明信片/钥匙扣/平面拼图/纸质日历", "keywords": ["明信片", "钥匙扣", "拼图", "日历", "卡套"], "apps": "凑单/盖章耗材", "moq": "50-500件", "cost": "¥0.8-8", "price": "¥9.9-39", "margin": "55%-75%", "fixed_fee": "刀模¥200-800", "tip": "极度红海；日历具强季节死库存风险"},
    {"id": "M17", "tier": "D", "score": 54, "track": "易碎传统大瓷瓶/重型发条盒/擦手巾/塑料笔", "keywords": ["瓷器", "花瓶", "擦手巾", "亚克力笔", "民歌音乐盒"], "apps": "仅外事定制或精简", "moq": "200-1,000件", "cost": "偏高或地摊感", "price": "难动销", "margin": "净利极低", "fixed_fee": "开模高/易损", "tip": "高破损高滞销或拉低品牌调性，建议暂缓或重构"},
    {"id": "M18", "tier": "D", "score": 45, "track": "无IP白牌盲盒/仿纪念纸币/擦边盗版谷", "keywords": ["纸币", "钞票", "纪念钞", "白牌盲盒", "盗版"], "apps": "合规高危禁区", "moq": "—", "cost": "—", "price": "下架风险", "margin": "合规清零风险", "fixed_fee": "法律风险", "tip": "仿纸币触碰《人民币管理条例》，须改名“版画纪念票”去币化"},
]

WEIGHTS = {
    "market": 0.25,      # 市场增速与景气度
    "social": 0.25,      # 社媒破圈与自然流量
    "moat": 0.20,        # 情绪壁垒与抗抄袭
    "economics": 0.15,   # 毛利与复购能力
    "feasibility": 0.15, # 供应链友好与低风险
}
REQUIRED_DIMENSIONS = tuple(WEIGHTS.keys())

_EXPLICIT_FOOD_TERMS = (
    "雪糕", "冰糕", "冷饮", "饮用水", "矿泉水", "糕点", "曲奇", "月饼",
    "零食", "食品", "糖果", "巧克力", "咖啡豆", "咖啡液", "奶茶", "饮料",
    "茶饮", "茶叶", "青砖茶", "茶砖", "茶礼", "茶包", "代用茶", "绿茶", "红茶",
    "乌龙茶", "普洱茶", "花茶", "白茶", "紧压茶", "冲泡", "食用", "可食",
)
_NON_FOOD_ARTIFACT_TERMS = (
    "书签", "冰箱贴", "徽章", "吧唧", "钥匙扣", "帆布袋", "托特包", "笔记本",
    "手账", "明信片", "尺", "立牌", "挂件", "挂饰", "摆件", "盲盒", "玩偶",
    "毛绒", "香囊", "福包", "折扇", "漆扇", "贴纸", "胶带", "卡套", "文具",
)
_NON_FOOD_TEA_CONTEXTS = ("茶文化", "茶道", "茶艺", "茶韵", "茶经", "茶具", "茶杯", "茶宠", "茶席", "茶芽纹")


def _is_food_product(name: str, category: str = "", notes: str = "") -> bool:
    """09-2 contextual food check: avoid misclassifying '茶文化书签' as food."""
    text = f"{name} {category} {notes}".lower()
    if any(k in text for k in _EXPLICIT_FOOD_TERMS):
        return True
    if "茶" in text:
        has_non_food_ctx = any(k in text for k in _NON_FOOD_ARTIFACT_TERMS) or any(
            k in text for k in _NON_FOOD_TEA_CONTEXTS
        )
        if has_non_food_ctx:
            return False
        # Standalone '茶' without stationery/cultural-artifact context triggers review
        return True
    return False


def detect_risks(name: str, category: str = "", notes: str = "") -> list[str]:
    text = f"{name} {category} {notes}".lower()
    risks: list[str] = []
    if any(k in text for k in ["纸币", "钞票", "纪念钞", "人民币"]):
        risks.append("【合规红线】含货币/纸币字样或样式，易触碰《人民币管理条例》遭平台下架，须去币化改名为“雕刻版画纪念票”")
    if _is_food_product(name, category, notes):
        risks.append("【食品合规】需核验代工厂 SC 食品资质、保质期、标签规范与冷链/防潮损耗（涉及接触食品模具/容器另核 GB 4806 系列标准）")
    if any(k in text for k in ["夜灯", "走马灯", "声光", "插电", "充电", "发光", "台灯", "小灯"]):
        risks.append("【电子3C】需提前核实电商平台 3C 认证要求（认证单元约 ¥8,000-25,000）及马达静音品控")
    if any(k in text for k in ["帆布", "托特包", "无纺布"]):
        risks.append("【红海滞销预警】常规袋类为行业滞销重灾区，建议转为满赠或捆绑爆款换购")
    if any(k in text for k in ["日历", "台历"]):
        risks.append("【季节死库存】强时效性品类，过 Q1 极易积压，建议改为万年历或限量预售")
    if any(k in text for k in ["瓷器", "花瓶", "陶瓷"]):
        risks.append("【易碎损耗】陶瓷类须计提 5%-10% 破损率与防碎包材，大摆件散客端难动销")
    if any(k in text for k in ["集章", "通关文牒", "盖章"]):
        risks.append("【品控要点】纸张克重须 ≥160g 防渗墨并采用 180° 平摊装订")
    if any(k in text for k in ["nfc", "音频卡"]):
        risks.append("【履约要点】NFC 音频须托管于官方长期稳定域名，避免外链失效引发差评")
    return risks


def assign_tier(score: float, has_currency_blocker: bool = False) -> tuple[str, str]:
    if has_currency_blocker:
        return "D", "合规红线预警：须先整改去币化后再评估"
    if score >= 90:
        return "S", "现象级爆款引擎：优先重仓打样（建议预算 50%）"
    if score >= 83:
        return "A", "主力畅销基本盘：首批重点投产（建议预算 35%）"
    if score >= 72:
        return "B", "细分圈层/B2B礼赠：小批试产或按单预售（建议预算 15%）"
    if score >= 60:
        return "C", "红海常规/配套款：精简SKU或转满赠搭售"
    return "D", "高风险/易滞销款：建议暂缓大货或彻底重构"


def evaluate_catalog(data: dict[str, Any]) -> dict[str, Any]:
    """09-1 / 09-2: Score complete items; NEVER default missing dimensions to 70."""
    project_name = data.get("project", "未命名文创项目")
    role = data.get("role", "综合/未指定角色")
    items = data.get("items", [])

    ranked: list[dict[str, Any]] = []
    unranked: list[dict[str, Any]] = []

    for idx, it in enumerate(items, 1):
        scores = it.get("scores") if isinstance(it.get("scores"), dict) else {}
        missing_dims = []
        parsed_scores: dict[str, float] = {}
        for dim in REQUIRED_DIMENSIONS:
            raw = scores.get(dim)
            if raw is None or isinstance(raw, bool):
                missing_dims.append(dim)
                continue
            try:
                val = float(raw)
                if math.isnan(val) or math.isinf(val) or not (0.0 <= val <= 100.0):
                    missing_dims.append(dim)
                else:
                    parsed_scores[dim] = val
            except (TypeError, ValueError):
                missing_dims.append(dim)

        risks = detect_risks(it.get("name", ""), it.get("category", ""), it.get("notes", ""))
        evidence = it.get("evidence") or []
        evidence_note = (
            "已有取样来源记录" if evidence else "缺少显式取样证据（仅作待核参考，建议补齐渠道/日期/标价口径）"
        )

        if missing_dims:
            unranked.append({
                "index": idx,
                "name": it.get("name", f"产品{idx}"),
                "category": it.get("category", "未分类"),
                "scores": scores,
                "missing_dimensions": missing_dims,
                "total": None,
                "tier": "待核",
                "ranked": False,
                "advice": f"缺少维度评分（{', '.join(missing_dims)}），严禁默认补 70 分，补齐证据后再参与排名",
                "target_price": it.get("target_price", ""),
                "est_cost": it.get("est_cost", ""),
                "channels": it.get("channels", []),
                "risks": risks,
                "evidence": evidence,
                "evidence_note": evidence_note,
                "notes": it.get("notes", ""),
            })
            continue

        total = round(sum(parsed_scores[d] * WEIGHTS[d] for d in REQUIRED_DIMENSIONS), 1)
        currency_block = any("【合规红线】" in r for r in risks)
        tier, advice = assign_tier(total, currency_block)
        ranked.append({
            "index": idx,
            "name": it.get("name", f"产品{idx}"),
            "category": it.get("category", "未分类"),
            "scores": parsed_scores,
            "missing_dimensions": [],
            "total": total,
            "tier": tier,
            "ranked": True,
            "advice": advice,
            "target_price": it.get("target_price", ""),
            "est_cost": it.get("est_cost", ""),
            "channels": it.get("channels", []),
            "risks": risks,
            "evidence": evidence,
            "evidence_note": evidence_note,
            "notes": it.get("notes", ""),
        })

    tier_order = {"S": 0, "A": 1, "B": 2, "C": 3, "D": 4}
    ranked.sort(key=lambda x: (tier_order[x["tier"]], -x["total"]))
    tier_counts = {t: sum(1 for x in ranked if x["tier"] == t) for t in ["S", "A", "B", "C", "D"]}
    tier_counts["待核"] = len(unranked)

    return {
        "project": project_name,
        "role": role,
        "weights": WEIGHTS,
        "tier_summary": tier_counts,
        "ranked_items": ranked,
        "unranked_items": unranked,
    }


def calculate_bom_profit(
    bom: list[dict[str, Any]],
    retail_price: float,
    production_qty: int,
    effective_sales_qty: int | None = None,
    one_time_fees: list[dict[str, Any]] | None = None,
    channel_rate: float = 0.25,
    shipping: float = 4.5,
    return_rate: float = 0.12,
    is_reorder: bool = False,
    unit_discount: float = 1.0,
) -> dict[str, Any]:
    """10-1 / 10-2: Versioned BOM cost accounting; missing prices never default to 0;
    distinguishes production qty, effective sales qty, unsold inventory, and first-batch vs reorder amortization."""
    if not isinstance(bom, list) or not bom:
        raise ValueError("必须提供非空 BOM 成本底表")
    if retail_price is None or float(retail_price) <= 0:
        raise ValueError("零售价必须大于 0")
    if not isinstance(production_qty, int) or production_qty <= 0:
        raise ValueError("生产数量必须为大于 0 的整数")
    sales_qty = production_qty if effective_sales_qty is None else int(effective_sales_qty)
    if sales_qty <= 0 or sales_qty > production_qty:
        raise ValueError("有效销量必须大于 0 且不超过生产数量")

    category_totals: dict[str, float] = {}
    estimated_items: list[str] = []
    quoted_items: list[str] = []
    missing_prices: list[str] = []

    for row in bom:
        name = str(row.get("item", "未命名物料"))
        cat = str(row.get("category", "其他"))
        uc = row.get("unit_cost")
        if uc is None or isinstance(uc, bool):
            missing_prices.append(name)
            continue
        val = float(uc)
        if val < 0 or math.isnan(val) or math.isinf(val):
            missing_prices.append(name)
            continue
        adj_val = val * float(unit_discount) if cat in ("材料", "加工", "配件") else val
        category_totals[cat] = round(category_totals.get(cat, 0.0) + adj_val, 4)
        src_type = str(row.get("source_type", "估算"))
        if src_type == "实报":
            quoted_items.append(name)
        else:
            estimated_items.append(name)

    if missing_prices:
        raise ValueError(f"BOM 存在缺价项（{', '.join(missing_prices)}），不得按 0 计算，请补齐实报或标注估算值")

    one_time_total = 0.0
    for fee in (one_time_fees or []):
        amt = fee.get("amount")
        if amt is None or isinstance(amt, bool):
            raise ValueError(f"一次性费用缺价（{fee.get('item', '未命名')}），不得按 0 计算")
        if is_reorder and fee.get("recoverable_on_first_batch", True):
            continue
        one_time_total += float(amt)

    direct_cost_per_unit = sum(category_totals.values())
    pack_cost = category_totals.get("包装", 0.0)
    channel_fee = float(retail_price) * float(channel_rate)
    return_drag = (float(shipping) * 1.5 + pack_cost) * float(return_rate)
    contrib_per_unit = float(retail_price) - direct_cost_per_unit - channel_fee - float(shipping) - return_drag

    unsold_inventory = production_qty - sales_qty
    unsold_cost_total = direct_cost_per_unit * unsold_inventory
    total_investment = round(direct_cost_per_unit * production_qty + one_time_total, 2)
    fixed_plus_inventory = one_time_total + unsold_cost_total
    amortized_per_sold = fixed_plus_inventory / sales_qty
    net_per_effective_unit = contrib_per_unit - amortized_per_sold
    net_total = round(net_per_effective_unit * sales_qty, 2)

    if contrib_per_unit <= 0:
        bep_units = None
        verdict = "【高危亏损】单件单位贡献不为正，无法按此条件回本，须提价、降成本或调整渠道结构"
    else:
        bep_units = math.ceil(one_time_total / contrib_per_unit) if one_time_total > 0 else 1
        if bep_units > sales_qty:
            verdict = f"【压货警告】盈亏平衡销量（{bep_units} 件）高于预计有效销量（{sales_qty} 件），需压低一次性费用或转预售"
        elif (net_per_effective_unit / float(retail_price)) < 0.15:
            verdict = "【薄利预警】扣除渠道、退货与库存摊销后净利率低于 15%"
        else:
            verdict = "【财务健康】单位贡献为正且在目标销量内可回本"

    return {
        "is_reorder": is_reorder,
        "production_qty": production_qty,
        "effective_sales_qty": sales_qty,
        "unsold_inventory": unsold_inventory,
        "category_breakdown": {k: round(v, 2) for k, v in category_totals.items()},
        "quoted_items": quoted_items,
        "estimated_items": estimated_items,
        "one_time_amortized_total": round(one_time_total, 2),
        "metrics": {
            "direct_cost_per_unit": round(direct_cost_per_unit, 2),
            "channel_and_ad_fee_per_unit": round(channel_fee, 2),
            "return_loss_per_unit": round(return_drag, 2),
            "contribution_margin_per_unit": round(contrib_per_unit, 2),
            "net_profit_per_effective_unit": round(net_per_effective_unit, 2),
            "breakeven_units": bep_units,
            "total_investment": total_investment,
            "estimated_total_net_profit": net_total,
        },
        "net_profit_per_effective_unit": round(net_per_effective_unit, 2),
        "verdict": verdict,
    }


def compare_batches(
    bom: list[dict[str, Any]],
    retail_price: float,
    batches: list[int] | None = None,
    one_time_fees: list[dict[str, Any]] | None = None,
    sell_through_rate: float = 0.90,
    channel_rate: float = 0.25,
    shipping: float = 4.5,
    return_rate: float = 0.12,
    tier_discounts: dict[int, float] | None = None,
) -> dict[str, Any]:
    """10-2: Compare candidate batches (default 100/500/1000/3000/5000) for first batch & reorder."""
    qtys = list(batches or [100, 500, 1000, 3000, 5000])
    tiers = sorted((tier_discounts or {}).items())

    def discount_for(q: int) -> float:
        d = 1.0
        for threshold, factor in tiers:
            if q >= threshold:
                d = factor
        return d

    first_rows = []
    reorder_rows = []
    for q in qtys:
        eff = max(1, int(round(q * sell_through_rate)))
        disc = discount_for(q)
        first_rows.append(
            calculate_bom_profit(
                bom=bom,
                retail_price=retail_price,
                production_qty=q,
                effective_sales_qty=eff,
                one_time_fees=one_time_fees,
                channel_rate=channel_rate,
                shipping=shipping,
                return_rate=return_rate,
                is_reorder=False,
                unit_discount=disc,
            )
        )
        reorder_rows.append(
            calculate_bom_profit(
                bom=bom,
                retail_price=retail_price,
                production_qty=q,
                effective_sales_qty=eff,
                one_time_fees=one_time_fees,
                channel_rate=channel_rate,
                shipping=shipping,
                return_rate=return_rate,
                is_reorder=True,
                unit_discount=disc,
            )
        )
    return {"first_batch": first_rows, "reorder_batch": reorder_rows}


def cmd_benchmark(args: argparse.Namespace) -> None:
    q = (args.query or "").strip().lower()
    rows = []
    for item in BENCHMARKS:
        if not q or q in item["track"].lower() or q in item["tier"].lower() or any(q in kw.lower() for kw in item["keywords"]):
            rows.append(item)
    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return
    if not rows:
        print(f"未命中关键词「{args.query}」，可省略 --query 查看全部 18 大赛道。")
        return
    print(f"# 中国文创赛道基准检索结果（共 {len(rows)} 项）\n")
    print("| 梯队 | 编号 | 核心赛道 | 基准分 | 主力平台 | MOQ | 参考成本 | 主流售价 | 一次性费用 | 实操要点 |")
    print("| :---: | :---: | :--- | :---: | :--- | :--- | :--- | :--- | :--- | :--- |")
    for r in rows:
        print(f"| **{r['tier']}** | {r['id']} | {r['track']} | {r['score']} | {r['apps']} | {r['moq']} | {r['cost']} | {r['price']} | {r['fixed_fee']} | {r['tip']} |")


def cmd_rank(args: argparse.Namespace) -> None:
    in_path = Path(args.input)
    data = json.loads(in_path.read_text(encoding="utf-8-sig"))
    result = evaluate_catalog(data)
    tier_counts = result["tier_summary"]
    evaluated = result["ranked_items"]
    unranked = result["unranked_items"]

    md_lines = [
        f"# {result['project']} · 中国市场可行性分级排序报告",
        "",
        f"- **入局角色定位**：{result['role']}",
        f"- **评估样本量**：共 {len(evaluated) + len(unranked)} 款（已排名 {len(evaluated)} 款：S级 {tier_counts['S']} / A级 {tier_counts['A']} / B级 {tier_counts['B']} / C级 {tier_counts['C']} / D级 {tier_counts['D']}；缺项待核 {tier_counts['待核']} 款）",
        "- **评估模型权重**：市场景气 25% + 社媒破圈 25% + 情绪抗抄袭 20% + 毛利复购 15% + 供应链友好 15%（缺项不默认补 70 分）",
        "",
        "## 分级排序总表",
        "",
        "| 排名 | 梯队 | 综合分 | 产品名称 | 品类 | 估算成本 / 售价 | 核心渠道 | 行动建议与风险预警 |",
        "| :---: | :---: | :---: | :--- | :--- | :---: | :--- | :--- |",
    ]
    for rank_no, x in enumerate(evaluated, 1):
        price_col = f"{x['est_cost'] or '-'} / {x['target_price'] or '-'}"
        ch_col = "、".join(x["channels"]) if x["channels"] else "-"
        risk_str = "；".join(x["risks"]) if x["risks"] else "无显著红线"
        md_lines.append(
            f"| {rank_no} | **{x['tier']}** | **{x['total']}** | {x['name']} | {x['category']} | {price_col} | {ch_col} | {x['advice']}（{risk_str}） |"
        )

    if unranked:
        md_lines += ["", "## 缺项待核（暂不参与排名）", ""]
        for u in unranked:
            md_lines.append(f"- **{u['name']}**（{u['category']}）：缺少维度 `{', '.join(u['missing_dimensions'])}` —— {u['advice']}")

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    md_path = out_dir / "市场可行性分级报告.md"
    json_path = out_dir / "市场可行性分级报告.json"
    md_path.write_text("\n".join(md_lines) + "\n", encoding="utf-8")
    json_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"已生成分级报告：\n- {md_path}\n- {json_path}")


def cmd_profit(args: argparse.Namespace) -> None:
    unit_cost = float(args.unit_cost)
    pack_cost = float(args.pack_cost)
    price = float(args.price)
    qty = int(args.qty)
    if qty <= 0 or price <= 0:
        raise ValueError("首批生产数量与零售价均须大于 0")
    fixed_cost = float(args.fixed_cost)
    channel_rate = float(args.channel_rate)
    shipping = float(args.shipping)
    return_rate = float(args.return_rate)
    surcharge = 1.25 if (qty <= 100 and args.small_batch_surcharge) else 1.0

    adj_unit_cost = round(unit_cost * surcharge, 2)
    direct_cost = adj_unit_cost + pack_cost
    gross_profit = price - direct_cost
    gross_margin = (gross_profit / price) if price > 0 else 0.0

    channel_fee = price * channel_rate
    return_drag = (shipping * 1.5 + pack_cost) * return_rate
    contrib_per_unit = price - direct_cost - channel_fee - shipping - return_drag
    fixed_per_unit = (fixed_cost / qty) if qty > 0 else 0.0
    net_per_unit = contrib_per_unit - fixed_per_unit
    net_margin = (net_per_unit / price) if price > 0 else 0.0

    bep_units = math.ceil(fixed_cost / contrib_per_unit) if contrib_per_unit > 0 else None
    total_investment = round(direct_cost * qty + fixed_cost, 2)
    est_total_net = round(net_per_unit * qty, 2)

    if contrib_per_unit <= 0:
        verdict = "【高危亏损】单件单位贡献不为正，无法按此条件回本，严禁投流或大货生产，须提价/降成本或转套装销售"
    elif bep_units and bep_units > qty:
        verdict = f"【压货警告】盈亏平衡销量（{bep_units}件）高于首批订货量（{qty}件），须降低开模费或改预售模式"
    elif net_margin < 0.15:
        verdict = "【薄利预警】真实净利率低于 15%，易被退货或广告波动吞噬，建议搭配组合套装拉高客单价"
    else:
        verdict = "【财务健康】单品单位经济模型成立，具备小单快反或放量空间"

    report = {
        "inputs": {
            "unit_cost": unit_cost,
            "small_batch_multiplier": surcharge,
            "adjusted_unit_cost": adj_unit_cost,
            "pack_cost": pack_cost,
            "retail_price": price,
            "batch_qty": qty,
            "fixed_cost_mold_3c": fixed_cost,
            "channel_and_ad_rate": channel_rate,
            "shipping_per_order": shipping,
            "return_rate": return_rate,
        },
        "metrics": {
            "direct_cost_per_unit": round(direct_cost, 2),
            "gross_profit_per_unit": round(gross_profit, 2),
            "gross_margin_pct": round(gross_margin * 100, 1),
            "channel_and_ad_fee_per_unit": round(channel_fee, 2),
            "return_loss_per_unit": round(return_drag, 2),
            "contribution_margin_per_unit": round(contrib_per_unit, 2),
            "amortized_fixed_cost_per_unit": round(fixed_per_unit, 2),
            "net_profit_per_unit": round(net_per_unit, 2),
            "net_margin_pct": round(net_margin * 100, 1),
            "breakeven_units": bep_units,
            "initial_cash_required": total_investment,
            "estimated_batch_net_profit": est_total_net,
        },
        "verdict": verdict,
    }

    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"测算结果已写入：{out_path}")
    print(json.dumps(report, ensure_ascii=False, indent=2))


def cmd_bom(args: argparse.Namespace) -> None:
    in_path = Path(args.input)
    spec = json.loads(in_path.read_text(encoding="utf-8-sig"))
    bom = spec.get("bom")
    retail_price = spec.get("retail_price")
    one_time_fees = spec.get("one_time_fees")
    channel_rate = float(spec.get("channel_rate", args.channel_rate))
    shipping = float(spec.get("shipping", args.shipping))
    return_rate = float(spec.get("return_rate", args.return_rate))

    if args.compare or "batches" in spec:
        raw_discounts = spec.get("tier_discounts") or {}
        tier_discounts = {int(k): float(v) for k, v in raw_discounts.items()}
        batches = [int(q) for q in spec["batches"]] if "batches" in spec else None
        sell_through = float(spec.get("sell_through_rate", args.sell_through_rate))
        report = compare_batches(
            bom=bom,
            retail_price=retail_price,
            batches=batches,
            one_time_fees=one_time_fees,
            sell_through_rate=sell_through,
            channel_rate=channel_rate,
            shipping=shipping,
            return_rate=return_rate,
            tier_discounts=tier_discounts,
        )
    else:
        prod_qty = int(spec.get("production_qty", args.qty))
        eff_raw = spec.get("effective_sales_qty")
        eff_qty = int(eff_raw) if eff_raw is not None else None
        is_reorder = bool(spec.get("is_reorder", args.reorder))
        unit_discount = float(spec.get("unit_discount", 1.0))
        report = calculate_bom_profit(
            bom=bom,
            retail_price=retail_price,
            production_qty=prod_qty,
            effective_sales_qty=eff_qty,
            one_time_fees=one_time_fees,
            channel_rate=channel_rate,
            shipping=shipping,
            return_rate=return_rate,
            is_reorder=is_reorder,
            unit_discount=unit_discount,
        )

    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"BOM 测算结果已写入：{out_path}")
    print(json.dumps(report, ensure_ascii=False, indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(description="文创市场可行性分级与单位经济测算工具")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_b = sub.add_parser("benchmark", help="查询中国全品类文创18大核心赛道基准")
    p_b.add_argument("--query", default="", help="按赛道名称、梯队或产品关键词过滤")
    p_b.add_argument("--json", action="store_true", help="以 JSON 格式输出")
    p_b.set_defaults(func=cmd_benchmark)

    p_r = sub.add_parser("rank", help="对候选文创清单执行五维可行性分级与风险排查")
    p_r.add_argument("--input", required=True, help="候选产品 JSON 路径")
    p_r.add_argument("--out", required=True, help="输出目录（绝勿指向插件或设计资源库目录）")
    p_r.set_defaults(func=cmd_rank)

    p_p = sub.add_parser("profit", help="测算单品毛利、真实净利与盈亏平衡销量")
    p_p.add_argument("--unit-cost", type=float, required=True, help="出厂单件裸价（元）")
    p_p.add_argument("--pack-cost", type=float, default=3.0, help="包装与组套人工成本（元）")
    p_p.add_argument("--price", type=float, required=True, help="目标零售价（元）")
    p_p.add_argument("--qty", type=int, default=300, help="首批生产数量")
    p_p.add_argument("--fixed-cost", type=float, default=0.0, help="一次性费用：开模/版费/3D建模/3C认证（元）")
    p_p.add_argument("--channel-rate", type=float, default=0.25, help="平台佣金+投流费比或线下分成比例（默认 0.25）")
    p_p.add_argument("--shipping", type=float, default=4.5, help="单笔快递履约成本（元）")
    p_p.add_argument("--return-rate", type=float, default=0.12, help="预计退货率（小红书约0.12，抖音直播约0.30）")
    p_p.add_argument("--small-batch-surcharge", action="store_true", help="首批≤100件时自动按+25%%计提小单上浮")
    p_p.add_argument("--out", default="", help="可选：保存 JSON 结果路径")
    p_p.set_defaults(func=cmd_profit)

    p_bom = sub.add_parser("bom", help="按版本化 BOM 底表、首批/补单与多批量档位核算成本与单位经济")
    p_bom.add_argument("--input", required=True, help="BOM 规格 JSON 路径（含 bom、retail_price、one_time_fees 等）")
    p_bom.add_argument("--qty", type=int, default=500, help="单批次生产数量（未在 JSON 指定 production_qty 时生效）")
    p_bom.add_argument("--reorder", action="store_true", help="按补单核算（免除已在首单回收的开模/一次性费用）")
    p_bom.add_argument("--compare", action="store_true", help="对比多批量（默认 100/500/1000/3000/5000）首单与补单净利")
    p_bom.add_argument("--sell-through-rate", type=float, default=0.90, help="多批量对比时的预计售罄率（默认 0.90）")
    p_bom.add_argument("--channel-rate", type=float, default=0.25, help="默认渠道/投流费比（JSON 未指定时使用）")
    p_bom.add_argument("--shipping", type=float, default=4.5, help="默认单笔快递费（JSON 未指定时使用）")
    p_bom.add_argument("--return-rate", type=float, default=0.12, help="默认预计退货率（JSON 未指定时使用）")
    p_bom.add_argument("--out", default="", help="可选：保存 JSON 结果路径")
    p_bom.set_defaults(func=cmd_bom)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
