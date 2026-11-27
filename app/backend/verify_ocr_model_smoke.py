"""Optional live-provider acceptance check using synthetic data only."""
import json
import os
from pathlib import Path
import re
import sys
import tempfile

if '--live' not in sys.argv:
    raise SystemExit('Add --live to test the configured model with synthetic reports.')

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
config = root / '.env'
if config.exists():
    for line in config.read_text(encoding='utf-8-sig').splitlines():
        if '=' not in line or line.lstrip().startswith('#'):
            continue
        key, value = line.split('=', 1)
        if key.strip() in {'ASSISTANT_API_KEY', 'ASSISTANT_MODEL', 'ASSISTANT_API_BASE', 'OPENAI_API_KEY', 'OPENAI_MODEL', 'OPENAI_API_BASE'}:
            os.environ.setdefault(key.strip(), value.strip().strip('\"\''))

with tempfile.TemporaryDirectory() as tmp:
    os.environ['DATABASE_URL'] = 'sqlite:///' + str(Path(tmp) / 'smoke.db')
    os.environ['DATA_DIR'] = str(Path(tmp) / 'files')
    os.environ['OCR_WORKER'] = '0'
    from backend.main import validated_report_reply, model_configuration, engine
    from backend.medical_context import current_report_evidence, assemble_report_context, combine_report_contexts
    if not all(model_configuration()[:2]):
        raise SystemExit('No model credentials configured.')
    old = current_report_evidence(1, '2024-01-03', [], [{
        'id': 1, 'code': 'ldl', 'value': 3.5, 'unit': 'mmol/L', 'measured_at': '2024-01-03',
        'condition': '未注明', 'ref_low': 0, 'ref_high': 3.12,
    }])
    new = current_report_evidence(2, '2025-01-03', [
        {'code': 'ldl', 'value': 2.8, 'unit': 'mmol/L', 'ref_low': 0, 'ref_high': 3.12},
        {'code': 'glucose', 'value': 5.0, 'unit': 'mmol/L', 'ref_low': 3.9, 'ref_high': 6.1},
    ], [])
    context = combine_report_contexts([assemble_report_context(row, [], [], [], [], []) for row in (old, new)])
    try:
        answer = validated_report_reply(context, [], '这两份是合成测试报告。请完整分析并比较，明确计算 LDL 的差值和百分比变化，不要要求先人工确认。')
        checks = {
            'passed_validation': True,
            'difference_present': bool(re.search(r'0\.7', answer)),
            'percent_present': bool(re.search(r'20(?:\.0+)?\s*%', answer)),
            'recheck_mentions': answer.count('待核对'),
        }
        output = root / '.runtime' / 'ocr-model-smoke.json'
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps({**checks, 'answer': answer}, ensure_ascii=False, indent=2), encoding='utf-8')
        print(json.dumps(checks, ensure_ascii=False))
        assert checks['difference_present'] and checks['percent_present'], 'Comparison omitted required arithmetic'
        assert checks['recheck_mentions'] <= 1, 'Repeated OCR caveats'
    finally:
        engine.dispose()
