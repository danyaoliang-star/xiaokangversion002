// Isolated API fixtures: no user reports or external model calls are used.
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const assert = require('node:assert/strict');
const http = require('node:http');
const fs = require('node:fs');
const path = require('node:path');
const dist = path.resolve(__dirname, '../dist');
const server = http.createServer((req, res) => {
  const file = path.join(dist, req.url === '/' ? 'index.html' : req.url.split('?')[0]);
  res.setHeader('Content-Type', file.endsWith('.js') ? 'text/javascript' : file.endsWith('.css') ? 'text/css' : 'text/html');
  fs.createReadStream(file).on('error', () => res.end()).pipe(res);
});
const report = (id, name, status = 'done') => ({ id, name, test_name: name, mime: 'image/png', report_date: `2025-0${id % 8 + 1}-03`, ocr_status: status, indicators: [] });
(async () => {
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const browser = await chromium.launch({ channel: 'msedge', headless: true });
  try {
    const page = await browser.newPage({ viewport: { width: 390, height: 780 } });
    const errors = []; page.on('pageerror', error => errors.push(error.message));
    const reports = { 1: [report(1, '血脂检查'), report(2, '生化检查'), report(3, '待识别报告', 'queued'), report(4, '失败报告', 'failed')], 2: [report(20, '妈妈的报告')] };
    const chats = { 1: [{ id: 101, title: '报告分析', updated_at: new Date().toISOString() }], 2: [{ id: 201, title: '妈妈的对话', updated_at: new Date().toISOString() }] };
    const histories = { 101: [], 201: [] };
    const posts = [];
    const uploadPosts = [];
    let automaticReply;
    let rejectFirstAnalysis = true;
    let nextChat = 300, nextMessage = 1000, nextReport = 5;
    await page.route('**/api/v1/**', async route => {
      const req = route.request(); const url = new URL(req.url()); const p = url.pathname;
      const member = Number(p.match(/members\/(\d+)/)?.[1] || 1);
      let data = [];
      if (p.endsWith('/me')) data = { name: '测试账号', username: 'fixture' };
      else if (p.endsWith('/catalog')) data = {};
      else if (p.endsWith('/members')) data = [1, 2].map(id => ({ id, name: id === 1 ? '爸爸' : '妈妈', relation: id === 1 ? '父亲' : '母亲', scopes: id === 1 ? ['read', 'write', 'supervise'] : ['read'], birthday: '1970-01-01' }));
      else if (p.endsWith('/assistant/status')) data = { configured: true, model: 'fixture', memory_destination: 'https://model.test/v1' };
      else if (p.endsWith('/assistant/conversations')) {
        if (req.method() === 'POST') {
          data = { id: nextChat++, title: '新对话', updated_at: new Date().toISOString() };
          chats[member].unshift(data); histories[data.id] = [];
        } else data = chats[member];
      } else if (p.endsWith('/assistant/messages')) {
        if (req.method() === 'POST') {
          const body = req.postDataJSON(); posts.push({ member, ...body });
          const ids = body.report_ids || [];
          const isPastedReport = body.model_destination && body.content.includes('参考范围') && body.content.includes('\n');
          const fallback = ids.length > 0 && rejectFirstAnalysis;
          if (fallback) rejectFirstAnalysis = false;
          let reply = `请选择要分析的报告。当前健康档案：${member === 1 ? '爸爸' : '妈妈'}。`;
          if (fallback) reply = '以下是基础 OCR 结果，完整医学解读尚未生成。\n\n' + '旧版识别明细。\n\n'.repeat(30) + '医学解读未完成：模型回答未通过数据来源核验';
          else if (ids.length) reply = '已完成所选报告的分析。';
          else if (isPastedReport) reply = '已完成粘贴报告的分析。';
          const pair = [
            { id: nextMessage++, role: 'user', content: body.content, report_ids: ids, created_at: new Date().toISOString() },
            { id: nextMessage++, role: 'assistant', content: reply, mode: fallback ? 'archive' : ids.length || isPastedReport ? 'model' : 'report_selection', report_ids: ids.length ? ids : undefined, created_at: new Date().toISOString() },
          ];
          histories[body.conversation_id].push(...pair); data = { messages: pair };
        } else data = histories[Number(url.searchParams.get('conversation_id'))] || [];
      } else if (p.endsWith('/reports') && req.method() === 'POST') {
        const payload = req.postDataBuffer().toString('utf8');
        uploadPosts.push(payload);
        const item = report(nextReport++, '新上传报告', 'queued'); reports[member].push(item);
        const chat = Number(url.searchParams.get('conversation_id'));
        const content = payload.match(/name="content"\r\n\r\n(.*?)\r\n/)?.[1] || '';
        const automatic = url.searchParams.get('analysis') === 'auto';
        histories[chat].push({ id: nextMessage++, role: 'user', content, mode: automatic ? 'report_auto_upload' : 'report_upload', report_ids: [item.id],
          attachments: [{ report_id: item.id, name: 'report.pdf', mime: 'application/pdf', url: '/fixture.pdf' }] });
        if (automatic) {
          automaticReply = { id: nextMessage++, role: 'assistant', content: '', mode: 'report_auto', report_ids: [item.id],
            auto_analysis: 'recognizing', auto_analysis_note: '正在识别报告，完成后小康会自动解读。' };
          histories[chat].push(automaticReply);
        }
        data = { reports: [item] };
      } else if (/\/reports(?:\/\d+)?$/.test(p)) data = p.endsWith('/reports') ? reports[member] : reports[member].find(row => row.id === Number(p.split('/').at(-1)));
      else if (p.endsWith('/health')) data = { connected: false, daily: [] };
      await route.fulfill({ json: data });
    });
    const ask = async text => {
      await page.getByRole('textbox', { name: '向小康提问' }).fill(text);
      await page.getByRole('button', { name: '发送消息', exact: true }).click();
      await page.getByRole('form', { name: '选择分析报告' }).waitFor();
    };
    const picker = () => page.getByRole('form', { name: '选择分析报告' });
    const analyze = () => picker().getByRole('button', { name: /^分析|等待识别完成/ });
    const consent = () => page.getByRole('dialog', { name: '确认发送给 AI' });
    const sendDraft = () => page.getByRole('button', { name: '发送消息', exact: true }).click();
    const historyConsent = () => consent().getByRole('checkbox', { name: /相关历史指标/ });
    const backgroundConsent = () => consent().getByRole('checkbox', { name: /相关的目标、计划/ });
    const confirm = () => consent().getByRole('button', { name: '确认发送' }).click();
    const fresh = async () => { await page.getByRole('button', { name: '新建对话', exact: true }).click(); };
    await page.goto(`http://127.0.0.1:${server.address().port}`, { waitUntil: 'domcontentloaded' });
    const original = '分析一下我2个报告，重点说明异常';
    await ask(original);
    assert.match(await picker().innerText(), /当前健康档案：\s*爸爸/);
    assert(await picker().getByRole('checkbox', { name: /待识别报告/ }).isDisabled());
    assert(await picker().getByRole('checkbox', { name: /失败报告/ }).isDisabled());
    await picker().getByRole('checkbox', { name: /血脂检查/ }).check();
    assert(await analyze().isDisabled());
    await picker().getByRole('checkbox', { name: /生化检查/ }).check();
    assert(await analyze().isEnabled());
    const output = path.resolve(__dirname, '../.runtime/chat-ui-validation'); fs.mkdirSync(output, { recursive: true });
    for (const [width, height] of [[320, 640], [390, 780], [390, 360], [768, 800]]) {
      await page.setViewportSize({ width, height });
      await analyze().scrollIntoViewIfNeeded();
      assert(!(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth)));
      const box = await analyze().boundingBox(); assert(box && box.y >= 0 && box.y + box.height <= height);
    }
    await page.setViewportSize({ width: 390, height: 780 });
    await picker().scrollIntoViewIfNeeded();
    await page.screenshot({ path: path.join(output, 'report-selection.png') });
    await analyze().click();
    assert.match(await consent().innerText(), /https:\/\/model\.test\/v1/);
    assert.equal(posts.filter(row => row.report_ids.length).length, 0);
    assert(!await historyConsent().isChecked());
    assert(!await backgroundConsent().isChecked());
    await confirm();
    const retry = page.getByRole('button', { name: '重试解读', exact: true });
    await retry.waitFor();
    const fallback = page.locator('.chat-report-failure');
    assert(await fallback.getByText('报告解读未完成', { exact: true }).isVisible());
    assert.equal(await fallback.locator('details').getAttribute('open'), null);
    await retry.click();
    await historyConsent().check();
    await backgroundConsent().check();
    await confirm();
    await page.getByText('已完成所选报告的分析。', { exact: true }).waitFor();
    assert.equal(posts.at(-1).content, original);
    assert.deepEqual(posts.at(-1).report_ids, [1, 2]);
    assert.equal(posts.at(-1).model_destination, 'https://model.test/v1');
    assert.equal(posts.at(-1).include_report_history, true);
    assert.equal(posts.at(-1).include_health_context, true);
    assert.equal(await page.locator('.chat-message.assistant').last().locator('.chat-report-source').count(), 2);

    await fresh();
    const pasted = '体检报告 项目 结果 单位 参考范围\nLDL-C 3.8 mmol/L 0–3.4\n谷丙转氨酶 48 IU/L 9–48\n请分析这份报告。';
    const composer = page.getByRole('textbox', { name: '向小康提问' });
    await composer.fill(pasted);
    await composer.press('Enter');
    await historyConsent().waitFor();
    assert(!await historyConsent().isChecked());
    assert(!await backgroundConsent().isChecked());
    await historyConsent().check();
    await confirm();
    await page.getByText('已完成粘贴报告的分析。', { exact: true }).waitFor();
    assert.equal(posts.at(-1).content, pasted);
    assert.deepEqual(posts.at(-1).report_ids, []);
    assert.equal(posts.at(-1).include_report_history, true);

    // OCR and reload preserve the original task. Sending still requires a new decision.
    await fresh();
    const uploadQuestion = '分析一下我2个报告，重点比较日期';
    await ask(uploadQuestion);
    await picker().getByRole('checkbox', { name: /血脂检查/ }).check();
    await page.getByLabel('小康报告文件上传').setInputFiles({ name: 'report.pdf', mimeType: 'application/pdf', buffer: Buffer.from('%PDF fixture') });
    const caption = '请关注标星项';
    await page.getByRole('textbox', { name: '向小康提问' }).fill(caption);
    await page.getByText('发送后，报告原图将上传至云端识别。', { exact: true }).waitFor();
    assert.equal(uploadPosts.length, 0);
    await sendDraft();
    await picker().getByRole('status').getByText(/正在识别/).waitFor();
    assert.equal(uploadPosts.length, 1);
    assert.equal(await page.getByRole('dialog').count(), 0);
    assert.match(uploadPosts[0], /name="ocr_destination"\r\n\r\nhttps:\/\/api\.deepseek\.com/);
    assert.match(uploadPosts[0], /name="content"\r\n\r\n请关注标星项/);
    assert.equal(await page.locator('.chat-message.user').filter({ hasText: caption }).locator('.chat-document').count(), 1);
    assert(await analyze().isDisabled());
    await page.reload({ waitUntil: 'domcontentloaded' });
    await picker().getByRole('status').getByText(/正在识别/).waitFor();
    reports[1].find(row => row.id === 5).ocr_status = 'done';
    const beforeChoice = posts.length;
    await analyze().click();
    await consent().getByRole('button', { name: '取消', exact: true }).click();
    assert.equal(posts.length, beforeChoice);
    await analyze().click();
    await confirm();
    await page.getByText('已完成所选报告的分析。', { exact: true }).waitFor();
    assert.deepEqual(posts.at(-1).report_ids, [1, 5]);
    assert.equal(posts.at(-1).content, uploadQuestion);
    assert.equal(posts.filter(row => row.content === uploadQuestion && row.report_ids.length).length, 1);

    // Failed OCR stays visible, and switching member clears the pending task.
    await fresh(); await ask('分析2份报告');
    await picker().getByRole('checkbox', { name: /血脂检查/ }).check();
    await page.getByLabel('小康报告文件上传').setInputFiles({ name: 'failed.pdf', mimeType: 'application/pdf', buffer: Buffer.from('%PDF failed fixture') });
    await sendDraft();
    await picker().getByRole('status').getByText(/正在识别/).waitFor();
    reports[1].find(row => row.id === 6).ocr_status = 'failed';
    await picker().getByText(/识别失败，请取消该份/).waitFor();
    assert(await analyze().isDisabled());

    await fresh();
    await page.getByLabel('小康报告文件上传').setInputFiles({ name: 'automatic.pdf', mimeType: 'application/pdf', buffer: Buffer.from('%PDF fixture') });
    await page.getByRole('textbox', { name: '向小康提问' }).fill('这里最主要的发现是什么');
    await page.getByText('报告和问题将由云端识别、解读。', { exact: true }).waitFor();
    const uploadBackground = page.getByRole('checkbox', { name: /同时发送相关目标/ });
    assert(!await uploadBackground.isChecked());
    await uploadBackground.check();
    const modelPostsBeforeAutomatic = posts.length;
    await sendDraft();
    await page.getByText('正在识别报告，完成后小康会自动解读。', { exact: true }).waitFor();
    assert.equal(await page.getByRole('dialog').count(), 0);
    await page.reload({ waitUntil: 'domcontentloaded' });
    await page.getByText('正在识别报告，完成后小康会自动解读。', { exact: true }).waitFor();
    Object.assign(automaticReply, { content: '主要发现已经生成。', mode: 'model', auto_analysis: undefined, auto_analysis_note: undefined });
    await page.getByText('主要发现已经生成。', { exact: true }).waitFor();
    assert.equal(posts.length, modelPostsBeforeAutomatic);
    assert.match(uploadPosts.at(-1), /name="include_health_context"\r\n\r\ntrue/);
    assert.equal(await page.getByRole('button', { name: '让小康回答', exact: true }).count(), 0);

    const callsBeforeSwitch = posts.length;
    await page.getByRole('button', { name: '切换当前成员' }).click();
    await page.getByRole('button', { name: '切换到妈妈', exact: true }).click();
    await page.getByText('一起看看妈妈的健康近况吧。', { exact: false }).waitFor();
    assert.equal(await picker().count(), 0);
    assert.equal(posts.length, callsBeforeSwitch);
    await ask('分析报告');
    assert.equal(await picker().getByRole('button', { name: '上传报告', exact: true }).count(), 0);
    assert.equal(await picker().getByRole('checkbox').count(), 1);
    assert.deepEqual(errors, []);
    console.log('PASS: automatic report answers, report selection, model scope, cancel, OCR and reload, read-only access, four viewport sizes.');
  } finally { await browser.close(); server.close(); }
})().catch(error => { console.error(error); server.close(); process.exitCode = 1; });
