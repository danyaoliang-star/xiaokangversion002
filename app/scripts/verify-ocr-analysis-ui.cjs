// Synthetic API fixtures only: exercises the actual built Vue components.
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
(async () => {
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const browser = await chromium.launch({ channel: 'msedge', headless: true });
  try {
    const page = await browser.newPage({ viewport: { width: 390, height: 780 } });
    const errors = [], writes = [];
    const uploadedTo = [];
    const father = { id: 1, name: '测试成员', birthday: '1980-01-01', relation: '本人', scopes: ['read', 'write', 'supervise'] };
    const mother = { ...father, id: 2, name: '妈妈' };
    let availableMembers = [father, mother];
    let releaseUpload;
    const pendingUpload = new Promise(resolve => { releaseUpload = resolve; });
    page.on('pageerror', error => errors.push(error.message));
    const catalog = { ldl: { name: '低密度脂蛋白胆固醇', unit: 'mmol/L', group: '血脂' } };
    const record = (id, report_id, day, value, state) => ({ id, report_id, code: 'ldl', value, measured_at: day, condition: '未注明', ref_low: 0, ref_high: 3.12, note: '', data_state: state, source_kind: state === 'ocr' ? 'OCR 自动识别' : '人工确认' });
    const records = [record(-2000001, 2, '2025-02-03', 2.8, 'ocr'), record(11, 1, '2024-01-03', 3.5, 'confirmed')];
    const reports = [1, 2].map(id => ({ id, name: `fixture-${id}.png`, test_name: `血脂检查${id}`, status: id === 1 ? '已确认入档' : '待手动校对', mime: 'image/png', report_date: id === 1 ? '2024-01-03' : '2025-02-03', date_source: 'ocr', date_candidates: [], ocr_status: 'done', created_at: '2025-02-03T08:00', indicators: [] }));
    let revision = 1;
    await page.route('**/api/v1/**', async route => {
      const req = route.request(), url = new URL(req.url()), p = url.pathname;
      let data = [];
      if (p.endsWith('/me')) data = { name: '测试用户', username: 'fixture' };
      else if (p.endsWith('/catalog')) data = catalog;
      else if (p.endsWith('/members')) data = availableMembers;
      else if (p.endsWith('/observations')) data = records;
      else if (p.endsWith('/care')) data = { today: '2025-02-03', goals: [], followups: [] };
      else if (p.endsWith('/assistant/status')) data = { configured: false };
      else if (p.endsWith('/assistant/conversations')) data = [{ id: 1, title: '测试对话' }];
      else if (p.endsWith('/reports/1/review')) data = {
        revision, report_date: reports[0].report_date, ocr_status: 'done', catalog,
        candidates: [{ name: catalog.ldl.name, code: 'ldl', value: '3.5', unit: 'mmol/L', ref_low: 0, ref_high: 3.12, reference: '0-3.12', condition: '未注明', suggested: true, source_index: 0, source: '合成测试原文' }],
        existing_records: [records[1]], confirmation: { report_date: reports[0].report_date, confirmed_at: '2025-02-03', records: [records[1]] },
        data_states: [{ source_index: 0, state: revision === 1 ? 'confirmed' : 'corrected', issues: [] }], duplicate: null,
      };
      else if (p.endsWith('/reports/1/confirm')) {
        writes.push({ method: req.method(), body: req.postDataJSON() });
        records[1].value = req.postDataJSON().items[0].value;
        records[1].data_state = 'corrected'; records[1].source_kind = '已修正'; revision++;
        data = { confirmation: { report_date: reports[0].report_date, confirmed_at: '2025-02-03', records: [records[1]] } };
      } else if (p.endsWith('/reports') && req.method() === 'POST') {
        uploadedTo.push(Number(p.match(/members\/(\d+)/)[1]));
        if (uploadedTo.length === 1) await pendingUpload;
        data = { duplicate: false };
      } else if (/\/reports(?:\/\d+)?$/.test(p)) data = p.endsWith('/reports') ? (p.includes('/members/2/') ? [] : reports) : reports.find(row => row.id === Number(p.split('/').at(-1)));
      else if (/\/reports\/\d+\/(?:file|thumbnail)$/.test(p)) {
        await route.fulfill({ contentType: 'image/png', body: Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a/HsAAAAASUVORK5CYII=', 'base64') }); return;
      }
      await route.fulfill({ json: data });
    });
    await page.goto(`http://127.0.0.1:${server.address().port}`, { waitUntil: 'domcontentloaded' });
    const health = () => page.locator('.bottom-navigation').getByRole('button', { name: '健康', exact: true });
    await health().click();
    await page.getByRole('button', { name: /查看全部指标/ }).click();
    await page.locator('.health-metric-card').filter({ hasText: 'LDL-C' }).click();
    const summary = page.locator('.health-state').filter({ hasText: '变化幅度' });
    await summary.waitFor();
    assert.match(await summary.innerText(), /减少 0.70/);
    assert.match(await summary.innerText(), /-20.00%/);
    assert.match(await summary.innerText(), /条件未注明/);
    assert(!await summary.innerText().then(text => text.includes('待核对')));
    await health().click();
    await page.getByRole('button', { name: /体检报告.*上传、解读与归档/ }).click();
    await page.locator('.folder-report').filter({ hasText: '血脂检查1' }).click();
    await page.getByRole('button', { name: '查看已入档指标', exact: true }).click();
    const dialog = page.getByRole('dialog', { name: '报告指标校对' });
    await dialog.getByRole('button', { name: '修正历史指标' }).click();
    assert(await dialog.getByRole('button', { name: '让小康解读报告' }).isEnabled());
    await dialog.getByRole('textbox', { name: '结果 1', exact: true }).fill('2.6');
    assert.equal(await page.evaluate(() => window.jiaheHandleBack()), true);
    const discard = page.getByRole('dialog', { name: '未保存的校对修改' });
    await discard.getByRole('button', { name: '继续编辑' }).click();
    assert.equal(await dialog.getByRole('textbox', { name: '结果 1', exact: true }).inputValue(), '2.6');
    assert.equal(await page.evaluate(() => window.jiaheHandleBack()), true);
    await discard.getByRole('button', { name: '放弃修改' }).click();
    const reportDetail = page.getByRole('dialog', { name: '病历报告详情' });
    await reportDetail.waitFor();
    assert.equal(await page.evaluate(() => window.jiaheHandleBack()), true);
    await reportDetail.waitFor({ state: 'hidden' });
    await page.locator('.folder-report').filter({ hasText: '血脂检查1' }).click();
    await page.getByRole('button', { name: '查看已入档指标', exact: true }).click();
    await dialog.getByRole('button', { name: '修正历史指标' }).click();
    await dialog.getByRole('textbox', { name: '结果 1', exact: true }).fill('2.6');
    const save = dialog.getByRole('button', { name: '确认入档 1 项', exact: true });
    assert(await save.isDisabled());
    await dialog.getByRole('checkbox', { name: /我已核对所属成员/ }).check();
    await save.click();
    await dialog.getByText('1 项指标已保存', { exact: true }).waitFor();
    assert.equal(writes.length, 1);
    assert.equal(writes[0].method, 'PUT');
    assert.equal(writes[0].body.items[0].value, 2.6);
    assert.equal(records.length, 2);
    for (const width of [320, 390, 768]) {
      await page.setViewportSize({ width, height: 780 });
      assert(!await page.evaluate(() => document.documentElement.scrollWidth > innerWidth));
    }
    await dialog.getByRole('button', { name: '完成' }).click();
    await reportDetail.getByRole('button', { name: '关闭报告详情' }).click();
    const firstUpload = page.waitForRequest(request => request.method() === 'POST' && request.url().endsWith('/reports'));
    await page.getByLabel('病历夹文件上传', { exact: true }).setInputFiles(['a', 'b'].map(name => ({
      name: name + '.pdf', mimeType: 'application/pdf', buffer: Buffer.from('%PDF ' + name),
    })));
    await firstUpload;
    await page.getByText('正在为测试成员归档 2 份报告').waitFor();
    availableMembers = [mother];
    await page.evaluate(() => window.dispatchEvent(new Event('focus')));
    await page.getByText('妈妈的病历夹', { exact: true }).waitFor();
    releaseUpload();
    await page.getByText('已为测试成员归档 2 份新报告，正在本地识别').waitFor();
    assert.deepEqual(uploadedTo, [1, 1]);
    assert.deepEqual(errors, []);
    console.log('PASS: OCR/manual trends, audited PUT correction, draft-aware back navigation, and a two-file upload staying with the original member.');
  } finally { await browser.close(); server.close(); }
})().catch(error => { console.error(error); server.close(); process.exitCode = 1; });
