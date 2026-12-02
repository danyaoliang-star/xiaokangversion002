"""Opt-in local JSONL tracing for retrieval and report context."""

from datetime import datetime, timezone
from functools import lru_cache
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import secrets


@lru_cache(maxsize=1)
def _trace_logger():
    path = Path(__file__).resolve().parents[1] / '.runtime' / 'rag-debug.jsonl'
    path.parent.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(path, maxBytes=4 * 1024 * 1024, backupCount=2, encoding='utf-8')
    # The trace stays out of server logs, metrics and terminal output.
    log = logging.Logger('jiahe.rag_debug', level=logging.INFO)
    log.addHandler(handler)
    return log


def new_trace():
    return secrets.token_hex(8) if os.getenv('KNOWLEDGE_DEBUG') == '1' else None


def record(trace_id, stage, **fields):
    if not trace_id:
        return
    try:
        value = {'time': datetime.now(timezone.utc).isoformat(), 'trace_id': trace_id, 'stage': stage, **fields}
        _trace_logger().info('%s', json.dumps(value, ensure_ascii=False))
    except (OSError, TypeError, ValueError):
        logging.getLogger(__name__).warning('Could not write local RAG trace (stage=%s)', stage)
