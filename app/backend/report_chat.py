"""Recognize short follow-ups whose subject is a report in the current chat."""

import re


_OCR_ISSUE = re.compile(
    r'(?:OCR|识别|读数|提取|项目名|数值|数字|单位|小数点|参考范围|参考区间|这一项|那一项|这行|那行)'
    r'.{0,14}(?:错[了的]|错误|出错|有错|有误|不对|不准|错位|串行|串列|对不上|弄反)', re.I,
)
_SHORT_ANALYSIS = re.compile(
    r'(?:请|能不能|可以|麻烦)?(?:帮我|给我|帮忙)?(?:再|继续|接着)?'
    r'(?:(?:分析|解读|解释|解一下|看一看|看看|看)(?:一下|下)?(?:这份|这张|这个|这次)?(?:吧|吗)?|'
    r'(?:这份|这张|这个|这次|上面这份)(?:呢|报告呢)|有什么(?:问题|异常)|(?:严重|正常)吗)',
)
_UPLOAD_HELP = re.compile(
    r'(?:怎么|如何|怎样|哪里|在哪|为什么|为啥).{0,16}(?:上传|传不上|添加附件|选文件|发送(?:报告|文件|图片))'
    r'|(?:支持|允许|能不能|可以|可不可以).{0,12}(?:上传|添加附件|发送(?:报告|文件|图片))'
    r'|(?:上传|附件|报告原件|报告文件).{0,16}(?:格式|大小|上限|限制|方法|步骤|失败|不了|在哪|怎么|吗|能传)'
    r'|(?:上传|发送)(?:了|完|后).{0,18}(?:去哪|在哪里|在哪|归到|存到)'
    r'|(?:pdf|jpe?g|png).{0,12}(?:能传|可以传|支持|能上传|可以上传)',
    re.I,
)
_MEDICAL_REQUEST = re.compile(
    r'解读|分析|解一下|有什么异常|哪里异常|是否异常|严重吗|是什么病|怎么治|有什么风险|是否确诊'
    r'|(?:偏高|偏低|升高|降低).{0,8}(?:怎么办|严重吗|怎么降|怎么治)',
)


def report_followup_intent(question):
    text = re.sub(r'[\s，。！？、；,.!?]+', '', question)
    if _OCR_ISSUE.search(text):
        return 'review'
    if _SHORT_ANALYSIS.fullmatch(text):
        return 'analysis'
    return None


def report_upload_help_intent(question):
    """Route file-handling questions locally, even when they name a test or disease."""
    text = re.sub(r'\s+', '', question)
    return bool(_UPLOAD_HELP.search(text) and not _MEDICAL_REQUEST.search(text))
