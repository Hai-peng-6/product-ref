"""Cultural element verification/translation and style control/series isolation
(Modules 12 & 13 — stdlib only).
"""
from __future__ import annotations

VALID_CULTURE_CATEGORIES = ('地理', '历史', '建筑', '非遗', '生态', '地方色彩', '文字', '行为')
VALID_FACT_LEVELS = ('可见特征', '用户设定', '已核事实', '创意假设')
VALID_STYLE_MODES = ('原创', '参考延展', '工程还原')


def audit_culture_elements(elements: list[dict]) -> dict:
    """12-1 / 12-2: Verify cultural element sources, fact levels, real building photos,
    inscription direction checks, source conflicts, and block hypotheses from factual copy."""
    if not isinstance(elements, list) or not elements:
        return {'ok': False, 'errors': ['文化元素清单为空'], 'warnings': []}

    errors: list[str] = []
    warnings: list[str] = []
    for idx, el in enumerate(elements, 1):
        name = str(el.get('name') or f'元素#{idx}')
        cat = str(el.get('category') or '')
        fact = str(el.get('fact_level') or '')
        src = el.get('source') if isinstance(el.get('source'), dict) else {}

        if cat not in VALID_CULTURE_CATEGORIES:
            errors.append(f'{name}：无效文化类别「{cat}」，应属于 {"/".join(VALID_CULTURE_CATEGORIES)}')
        if fact not in VALID_FACT_LEVELS:
            errors.append(f'{name}：缺少有效事实分级「{fact}」，应属于 {"/".join(VALID_FACT_LEVELS)}')

        if fact == '创意假设' and el.get('used_in_formal_copy_as_fact'):
            errors.append(f'{name}：属于「创意假设」或未核实内容，禁止作为事实写入正式文案')

        if fact == '已核事实':
            if not str(src.get('ref') or src.get('url') or '').strip():
                errors.append(f'{name}：标为「已核事实」但缺少来源定位（原图位置/章节/链接）')
            if not str(src.get('date') or '').strip():
                warnings.append(f'{name}：建议补充查证日期')

        if el.get('source_conflict'):
            errors.append(f'{name}：存在来源冲突，须先列明差异并查证确认，不得直接放行')

        if cat == '建筑':
            if not el.get('has_real_building_photo'):
                errors.append(f'{name}：涉及真实建筑必须附对应实景照片依据')
            if el.get('inscription_direction_checked') is False:
                errors.append(f'{name}：建筑/匾额题字方向尚未核对')

    return {'ok': not errors, 'errors': errors, 'warnings': warnings}


def audit_style_control(
    mode: str,
    locked_sku_changed: bool,
    palette: list[str],
    forbidden_elements: list[str],
    proposals: list[dict],
    user_selected_id: str | None = None,
) -> dict:
    """13-1 / 13-2: Enforce style control scope, engineering lock, forbidden/rejected element
    non-regression, and keep unselected proposals in candidate state."""
    errors: list[str] = []
    if mode not in VALID_STYLE_MODES:
        errors.append(f'无效风格模式「{mode}」，应属于 {"/".join(VALID_STYLE_MODES)}')
    if mode == '工程还原' and locked_sku_changed:
        errors.append('工程还原模式必须锁定原款，禁止反复改款或擅自更改主体造型')
    if not palette:
        errors.append('缺少色板记录')

    forbidden_set = {str(x).strip() for x in (forbidden_elements or []) if str(x).strip()}
    for prop in (proposals or []):
        pid = str(prop.get('id') or '未命名')
        elems = [str(x).strip() for x in (prop.get('elements') or [])]
        reused_bad = sorted(forbidden_set & set(elems))
        if reused_bad:
            errors.append(f'方案 {pid} 回流了已否决/禁用元素：{", ".join(reused_bad)}')

        st = str(prop.get('status') or '候选')
        if user_selected_id is None and st in ('已锁定', '已定稿', '已通过'):
            errors.append(f'方案 {pid} 未获用户明确选定，只应保留「候选」状态，禁止标为「{st}」')

    return {'ok': not errors, 'mode': mode, 'errors': errors}


def verify_series_isolation(
    before_series: dict[str, dict],
    after_series: dict[str, dict],
    edited_skus: list[str],
) -> dict:
    """13-2: Verify color swap preserves IP proportions and editing one SKU does not pollute others."""
    errors: list[str] = []
    edited = set(edited_skus or [])
    all_skus = sorted(set(before_series) | set(after_series))

    for sku in all_skus:
        b = before_series.get(sku)
        a = after_series.get(sku)
        if b is None or a is None:
            errors.append(f'系列款号异常增删：{sku}')
            continue
        if sku not in edited and a != b:
            errors.append(f'修改 {sorted(edited)} 时意外污染/串改了未编辑款 {sku}')
        if a.get('ip_proportion') != b.get('ip_proportion'):
            errors.append(
                f'款号 {sku} 在换色/修订中擅自改变了 IP 比例（{b.get("ip_proportion")} -> {a.get("ip_proportion")}）'
            )

    return {'ok': not errors, 'edited_skus': sorted(edited), 'errors': errors}
