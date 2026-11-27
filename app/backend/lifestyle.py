"""Evidence-linked lifestyle actions with bounded model selection."""
DIET_SOURCE = 'https://www.heart.org/en/healthy-living/healthy-eating/eat-smart/nutrition-basics/aha-diet-and-lifestyle-recommendations/'
ACTIVITY_SOURCE = 'https://www.who.int/news-room/fact-sheets/detail/physical-activity'
BP_SOURCE = 'https://www.heart.org/en/health-topics/high-blood-pressure/understanding-blood-pressure-readings/when-to-call-911-for-high-blood-pressure'


def lifestyle_actions(evidence, adult, readiness, special_care, memories):
    warnings = ['报告反映检查当时的情况，执行前请结合近期复查和已有医嘱。']
    high = [row for row in evidence if row['ref_high'] is not None and row['value'] > row['ref_high']]
    severe_bp = any(row['code'] == 'sbp' and row['value'] >= 180 or row['code'] == 'dbp' and row['value'] >= 120 for row in evidence)
    low_glucose = any(row['code'] in ('fbg', 'glucose') and row['ref_low'] is not None and row['value'] < row['ref_low'] for row in evidence)
    restriction = special_care or any(any(word in row['content'] for word in ['肾病', '透析', '心衰', '心力衰竭', '怀孕', '妊娠', '卧床', '运动禁忌', '胸痛']) for row in memories)
    actions = []

    def add(identifier, title, kind, avoid, alternative, note, rows):
        actions.append(dict(id=identifier, title=title, kind=kind, reduce=avoid, alternative=alternative,
                            note=note, evidence_ids=[row['id'] for row in rows],
                            basis='报告参考范围提示' if rows else '一般生活习惯建议',
                            reference=ACTIVITY_SOURCE if kind == '运动' else DIET_SOURCE))

    add('labels', '选餐时查看盐、糖和饱和脂肪标识', '饮食', '频繁选择高盐、高添加糖、高饱和脂肪的加工食品',
        '比较同类食品标签，结合自身过敏与饮食医嘱选择', '每天记录一次选餐或食品标签比较；特殊饮食按原有医嘱执行。', [])
    if adult and not restriction:
        lipid = [row for row in high if row['code'] in ('ldl', 'tc', 'apob')]
        sugar = [row for row in high if row['code'] in ('tg', 'fbg', 'glucose')]
        pressure = [row for row in high if row['code'] in ('sbp', 'dbp')]
        if lipid:
            add('fat_swap', '一餐减少肥肉、黄油或油炸食品', '饮食', '肥肉、黄油及频繁油炸的食物',
                '优先蒸煮等做法，选择自己能耐受的较低饱和脂肪食物', '完成一次选餐替换即可打卡；正常进餐，不追求极端低脂。', lipid)
        if sugar:
            add('sugar_swap', '今天用白水替代含糖饮料', '饮食', '含糖饮料和频繁的高添加糖零食',
                '饮水量按已有医嘱；正常规律进餐', '记录今天是否减少含糖饮料；使用降糖药时保持原有进餐与监测安排。', sugar)
        if pressure:
            add('salt_swap', '一餐少用酱料并减少腌制食品', '饮食', '腌制食品和大量酱料',
                '选择少盐做法，用原味食材搭配', '完成一餐少盐选择即可打卡；不自行改用含钾代盐。', pressure)
    if restriction or not adult:
        warnings.append('存在特殊健康情况或尚未确认成年，本轮提供选餐记录建议；具体饮食与运动方案请结合专业人员意见。')
    if severe_bp:
        warnings.append('所选报告中有收缩压达到180或舒张压达到120 mmHg的记录，请先确认当前血压并尽快联系医生；若当前同时有胸痛、明显气短、肢体无力等症状，应立即呼叫当地急救。')
    if low_glucose:
        warnings.append('报告中的血糖低于其参考下限，请先核对并结合用药和医生意见处理，再安排运动。')
    if adult and readiness == 'comfortable' and not restriction and not severe_bp and not low_glucose:
        add('walk', '按舒适节奏步行约10分钟', '运动', '突然增加运动强度或长时间憋气用力',
            '从可轻松交谈的步行开始，可按耐受分段完成',
            '这是起步目标，按身体反应逐步调整。出现胸痛、晕厥或明显气短应停止并及时就医。', [])
    else:
        warnings.append('本轮暂未安排运动任务。请先明确当前活动能力、近期不适及医生给出的活动限制。')
    if not high:
        warnings.append('已选指标未见超过其报告参考上限的记录；仍需结合个人风险与医生目标理解结果。')
    elif any(row['code'] not in ('ldl', 'tc', 'apob', 'tg', 'fbg', 'glucose', 'sbp', 'dbp') for row in high):
        warnings.append('部分超出参考范围的项目尚未纳入本轮饮食建议规则，请结合报告解读和医生意见继续核对。')
    return actions, warnings
