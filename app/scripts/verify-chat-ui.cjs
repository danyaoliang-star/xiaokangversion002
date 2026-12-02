// Uses existing bundled Playwright; all API data is isolated mock data.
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
const longAnswer = '# 指标趋势\n\n**指标趋势**\n\n' + Array.from({ length: 30 }, (_, i) => `第${i + 1}段中文说明，长文本自动换行。`).join('\n\n') + '\n\n- 第一项\n- 第二项\n\n1. 核对记录\n2. 查看日期\n\n<script>window.injected=true</script>\n[危险链接](javascript:alert(1))';
const cholesterolSource = {
  id: 'KB-001', title: '低密度脂蛋白胆固醇（LDL-C）', summary: '公开知识摘要',
  excerpt: '示例指南的原文片段', excerpt_kind: 'original',
  document: '中国血脂管理指南（基层版2024年）', publisher: '中国血脂管理指南修订联合专家委员会',
  url: 'https://www.chinagp.net/CN/Y2024/V27/I20/2429',
  section: '摘要', audience: '查看成人血脂化验的读者', version: '2024', published_year: 2024, printed_page: '2429',
};
(async () => {
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const browser = await chromium.launch({ channel: 'msedge', headless: true });
  try {
    const page = await browser.newPage({ viewport: { width: 390, height: 780 } });
    page.setDefaultTimeout(10000);
    const errors = []; page.on('pageerror', error => errors.push(error.message));
    await page.route('**/api/v1/**', async route => {
      const url = new URL(route.request().url()); const p = url.pathname;
      const memberId = Number(p.match(/members\/(\d+)/)?.[1] || 1);
      let data = [];
      if (p.endsWith('/me')) data = { name: '测试账号', username: 'fixture' };
      else if (p.endsWith('/catalog')) data = {};
      else if (p.endsWith('/members')) data = [1, 2].map(id => ({ id, name: id === 1 ? '爸爸' : '妈妈', relation: id === 1 ? '父亲' : '母亲', scopes: ['read', 'write', 'supervise'], birthday: '1970-01-01' }));
      else if (p.endsWith('/assistant/status')) data = { configured: false };
      else if (p.endsWith('/assistant/conversations')) data = Array.from({ length: 35 }, (_, i) => ({ id: memberId * 100 + i, title: (memberId === 1 ? '爸爸' : '妈妈') + '的对话' + '很长的标题'.repeat(8), updated_at: new Date().toISOString() }));
      else if (p.endsWith('/assistant/messages')) data = route.request().method() === 'POST' ? {
        messages: [{ id: 999, role: 'assistant', mode: 'knowledge', content: '**新回复**，已收到测试消息。[KB-001] [REPORT-002]',
          knowledge_sources: [cholesterolSource], report_sources: [{ id: 'REPORT-002', report_id: 2, date: '2025-12-08' }] }],
      } : [{ id: memberId, role: 'assistant', report_id: memberId, content: longAnswer, created_at: new Date().toISOString() }];
      else if (/\/reports(?:\/\d+)?$/.test(p)) {
        const report = { id: memberId, name: '生化检验报告', mime: 'image/png', report_date: '2025-12-08', ocr_status: 'done', indicators: [{ name: '谷氨酰转肽酶', value: '67', unit: 'IU/L', reference: '10-60', flag: '高于报告范围' }] };
        data = p.endsWith('/reports') ? [report] : report;
      }
      else if (p.endsWith('/health')) data = { connected: false, daily: [] };
      await route.fulfill({ json: data });
    });
    await page.goto(`http://127.0.0.1:${server.address().port}`, { waitUntil: 'domcontentloaded' });
    await page.locator('.markdown-message strong').first().waitFor();
    assert.equal(await page.locator('.markdown-message strong').first().innerText(), '指标趋势');
    assert.equal(await page.locator('.markdown-message h1').count(), 1);
    assert.equal(await page.locator('.markdown-message ul li').count(), 2);
    assert.equal(await page.locator('.markdown-message ol li').count(), 2);
    assert.equal(await page.locator('.markdown-message script, .markdown-message a[href^="javascript:"]').count(), 0);
    await page.locator('.chat-report-source summary').click();
    await page.locator('.source-indicators li').first().waitFor();
    assert.match(await page.locator('.source-indicators').innerText(), /67 IU\/L/);
    assert.match(await page.locator('.chat-report-source a').getAttribute('href'), /\/members\/1\/reports\/1\/file$/);
    await page.locator('.chat-report-source summary').click();
    for (const [width, height] of [[320, 640], [390, 780], [520, 900], [768, 800], [390, 360]]) {
      await page.setViewportSize({ width, height });
      await page.waitForFunction(h => Math.abs((visualViewport?.height ?? innerHeight) - h) < 2, height);
      await page.waitForFunction(h => Math.abs(document.querySelector('.bottom-navigation').getBoundingClientRect().bottom - h) < 2, height, { timeout:5000 });
      const geometry = await page.evaluate(() => {
        const rect = s => { const r = document.querySelector(s).getBoundingClientRect(); return { top:r.top, bottom:r.bottom, width:r.width, height:r.height }; };
        return { header:rect('.assistant-header'), list:rect('.conversation'), composer:rect('.composer-area'), nav:rect('.bottom-navigation'), overflow:document.documentElement.scrollWidth > innerWidth };
      });
      assert(geometry.list.height > 20, JSON.stringify(geometry));
      assert(Math.abs(geometry.composer.bottom - geometry.nav.top) < 2, JSON.stringify(geometry));
      assert(Math.abs(geometry.nav.bottom - height) < 2, JSON.stringify(geometry));
      assert(!geometry.overflow);
      await page.getByRole('button', { name: '打开对话列表', exact: true }).click();
      const panel = page.locator('.chat-history-panel');
      await panel.waitFor();
      assert.equal(await panel.evaluate(el => getComputedStyle(el).backgroundColor), 'rgb(248, 247, 255)');
      assert(await page.locator('.history-list').evaluate(el => el.scrollHeight > el.clientHeight));
      assert((await panel.boundingBox()).height <= height + 1);
      await page.getByRole('button', { name: '关闭对话列表', exact: true }).click();
      await page.getByRole('button', { name: '打开对话列表', exact: true }).click();
      await page.locator('.chat-history-backdrop').click({ position: { x: width - 2, y: 100 } });
      assert.equal(await panel.count(), 0);
    }
    await page.setViewportSize({ width:390, height:780 });
    await page.getByRole('button', { name:'切换当前成员' }).click();
    await page.getByRole('button', { name:'切换到妈妈', exact:true }).click();
    await page.getByText('正在聊 · 妈妈的健康档案', { exact:true }).waitFor();
    await page.getByRole('textbox', { name:'向小康提问' }).fill('布局测试消息');
    await page.getByRole('button', { name:'发送消息', exact:true }).click();
    await page.getByText('新回复', { exact:true }).waitFor();
    assert(await page.locator('.conversation').evaluate(el => el.scrollHeight - el.clientHeight - el.scrollTop < 3));
    const citation = page.getByRole('link', { name: /查看依据 中国血脂管理指南.*摘要.*第 2429 页/ });
    assert.equal(await citation.innerText(), '文献 1');
    assert(!/KB-001|REPORT-002/.test(await page.locator('.markdown-message').last().innerText()));
    await citation.focus();
    await page.keyboard.press('Enter');
    const sourceLink = page.getByRole('link', { name: cholesterolSource.document, exact: true });
    assert(await sourceLink.isVisible());
    assert.equal(await sourceLink.getAttribute('href'), cholesterolSource.url);
    assert.equal(await sourceLink.getAttribute('rel'), 'noopener noreferrer');
    assert(await page.getByText('印刷第 2429 页', { exact: true }).isVisible());
    assert(await page.getByText(cholesterolSource.excerpt, { exact: true }).isVisible());
    await page.getByRole('link', { name: '查看依据 报告 2025-12-08', exact: true }).click();
    const reportLink = page.locator('#chat-evidence-999-REPORT-002').getByRole('link', { name: '查看报告原件' });
    assert(await reportLink.isVisible());
    assert.match(await reportLink.getAttribute('href'), /\/members\/2\/reports\/2\/file$/);
    for (const tab of ['健康','计划','我的','小康']) {
      await page.locator('.bottom-navigation').getByRole('button', { name:tab, exact:true }).click();
      assert.equal(await page.locator('.bottom-navigation button.selected').innerText(), tab);
    }
    await page.waitForFunction(() => {
      const el = document.querySelector('.conversation');
      return document.querySelector('.markdown-message') && el.scrollHeight - el.clientHeight - el.scrollTop < 3;
    }).catch(async error => { console.log(await page.locator('.conversation').evaluate(el => ({ height:el.clientHeight, scroll:el.scrollTop, total:el.scrollHeight, text:el.innerText.slice(0,100) }))); throw error; });
    await page.getByRole('button', { name:'打开对话列表', exact:true }).click();
    await page.keyboard.press('Escape');
    assert.equal(await page.locator('.chat-history-panel').count(), 0);
    const output = path.resolve(__dirname, '../.runtime/chat-ui-validation');
    fs.mkdirSync(output, { recursive:true });
    await page.screenshot({ path:path.join(output, 'chat.png') });
    await page.getByRole('button', { name:'打开对话列表', exact:true }).click();
    await page.locator('.chat-history-panel').evaluate(el => Promise.all(el.getAnimations().map(animation => animation.finished)));
    await page.screenshot({ path:path.join(output, 'drawer.png') });
    assert.deepEqual(errors, []);
    console.log('PASS: Markdown + escaping; 5 viewport sizes (including keyboard-height simulation); drawer close/mask/list scrolling; member switch; mock send/latest scroll; four tabs.');
  } finally { await browser.close(); server.close(); }
})().catch(error => { console.error(error); server.close(); process.exitCode = 1; });
