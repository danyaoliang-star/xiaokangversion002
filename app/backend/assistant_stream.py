"""Bridge the synchronous chat workflow to a cancellable browser stream."""

import json
import logging

import anyio
import httpx
from fastapi import HTTPException
from fastapi.responses import StreamingResponse


MEDIA_TYPE = 'application/x-ndjson'
MAX_REPLY_CHARS = 12000
logger = logging.getLogger(__name__)


class ChatStreamResponse(StreamingResponse):
    def __init__(self, work):
        super().__init__(iter(()), media_type=MEDIA_TYPE,
                         headers={'Cache-Control': 'no-store', 'X-Accel-Buffering': 'no'})
        self.work = work

    async def stream_response(self, send):
        sender, receiver = anyio.create_memory_object_stream(12)

        async def write(event):
            line = json.dumps(event, ensure_ascii=False) + '\n'
            await send({'type': 'http.response.body', 'body': line.encode(), 'more_body': True})

        def produce():
            try:
                result = self.work(sender.send)
                event = {'type': 'complete', **result}
            except HTTPException as exc:
                event = {'type': 'error', 'message': str(exc.detail)}
            except Exception as exc:
                logger.warning('Assistant stream failed (%s)', type(exc).__name__)
                event = {'type': 'error', 'message': '小康暂时无法完成回答，请重试。'}
            anyio.from_thread.run(sender.send, event)

        async def run():
            async with sender:
                await anyio.to_thread.run_sync(produce)

        await send({'type': 'http.response.start', 'status': self.status_code, 'headers': self.raw_headers})
        async with anyio.create_task_group() as group:
            group.start_soon(run)
            try:
                await write({'type': 'start'})
                async with receiver:
                    while True:
                        event = None
                        with anyio.move_on_after(12):
                            try:
                                event = await receiver.receive()
                            except anyio.EndOfStream:
                                break
                        if event is None:
                            await write({'type': 'heartbeat'})
                        else:
                            await write(event)
            finally:
                group.cancel_scope.cancel()
        await send({'type': 'http.response.body', 'body': b'', 'more_body': False})


async def model_response(base, key, payload, streaming, delta, limit=MAX_REPLY_CHARS):
    """Read Chat Completions without forwarding provider reasoning or metadata."""
    headers = {'Authorization': 'Bearer ' + key}
    url = base + '/chat/completions'
    async with httpx.AsyncClient(timeout=httpx.Timeout(90, connect=15)) as client:
        if not streaming:
            response = await client.post(url, headers=headers, json=payload)
            response.raise_for_status()
            choice = response.json()['choices'][0]
            return choice['message']['content'], choice.get('finish_reason'), response.status_code

        headers['Accept'] = 'text/event-stream'
        async with client.stream('POST', url, headers=headers, json={**payload, 'stream': True}) as response:
            response.raise_for_status()
            if 'application/json' in response.headers.get('Content-Type', '').lower():
                await response.aread()
                choice = response.json()['choices'][0]
                return choice['message']['content'], choice.get('finish_reason'), response.status_code

            parts = []
            length = 0
            finish = None
            done = False
            async for line in response.aiter_lines():
                if not line.startswith('data:'):
                    continue
                data = line[5:].strip()
                if data == '[DONE]':
                    done = True
                    break
                choices = json.loads(data).get('choices') or []
                if not choices:
                    continue
                choice = choices[0]
                finish = choice.get('finish_reason') or finish
                content = (choice.get('delta') or {}).get('content')
                if not isinstance(content, str) or not content:
                    continue
                part = content[:limit - length]
                parts.append(part)
                length += len(part)
                if delta and part:
                    await delta(part)
                if length >= limit:
                    finish = 'length'
                    break
            if not done and finish is None:
                raise HTTPException(502, '模型连接中断，回答未完成。')
            if finish == 'content_filter':
                raise HTTPException(502, '模型未能完成回答，请调整问题后重试。')
            return ''.join(parts), finish, response.status_code
