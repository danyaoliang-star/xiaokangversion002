"""Explicit user-provided memories, never inferred diagnoses."""
import re
import hashlib
import unicodedata

CATEGORIES = {'allergy': '过敏与不耐受', 'medication': '用药情况', 'history': '既往情况',
              'family_history': '家族病史', 'preference': '生活偏好', 'other': '其他健康信息'}


def memory_text(value):
    return value.strip()


def fingerprint(value):
    normalized = re.sub(r'\s+', '', unicodedata.normalize('NFKC', value)).casefold()
    return hashlib.sha256(normalized.encode()).hexdigest()


def proposed_memory(question):
    match = re.fullmatch(r'(?:小康[，,、：:\s]*)?(?:请)?(?:帮我记住|请记住|记住|帮我记一下)[：:，,\s]*(.+)', question.strip(), re.S)
    if not match:
        return None
    content = match[1].strip()
    return {'content': content[:500], 'too_long': len(content) > 500} if content else None


def is_memory_query(question):
    return any(word in question for word in ['记住了什么', '记得什么', '健康记忆', '对话记忆', '我的过敏', '我对什么过敏', '我有哪些过敏', '我的用药', '我的家族病史'])


def memory_answer(question, rows):
    category = 'allergy' if '过敏' in question else 'medication' if '用药' in question else 'family_history' if '家族病史' in question else None
    selected = [row for row in rows if category is None or row.category == category]
    if not selected:
        return '当前成员没有这类生效中的健康记忆。这不表示没有过敏、用药或疾病史。可以说“帮我记住：……”并确认保存，或前往「我的 → 健康档案 → 健康记忆」补充。'
    return '以下是当前成员已保存、仍生效的用户提供信息（最多列出最近 20 条）：\n\n' + '\n\n'.join(
        f'· {CATEGORIES[row.category]}：{row.content}（记忆 #{row.id}，更新于 {row.updated_at[:10]}）' for row in selected[:20]
    ) + '\n\n这些内容来自用户陈述，不等同于医生核实的诊断或处方。可在「我的 → 健康档案 → 健康记忆」查看全部条目、修改、停用或移入回收站。'
