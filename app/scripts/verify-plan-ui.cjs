// Run against a fresh local demo database, with the production bundle served by FastAPI.
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright')
const assert = require('node:assert/strict')

const base = process.env.PLAN_TEST_URL
if (!base || new URL(base).hostname !== '127.0.0.1') throw new Error('Set PLAN_TEST_URL to an isolated local demo server')

async function verify(page) {
  page.setDefaultTimeout(10000)
  const errors = []
  page.on('pageerror', error => errors.push(error.message))
  await page.goto(base)
  const navigation = page.getByRole('navigation', { name: '主导航' })
  if (!(await navigation.isVisible())) console.log('请在打开的页面完成登录和验证码，等待最多 2 分钟。')
  await navigation.waitFor({ timeout: 120000 })
  await navigation.getByRole('button', { name: '计划', exact: true }).click()
  const center = page.getByRole('region', { name: '生活计划', exact: true })
  const firstTitle = await center.locator('.plan-task h3').first().textContent()
  const checked = center.locator('.plan-task').filter({ has: page.getByRole('heading', { name: firstTitle, exact: true }) })
  const sheet = page.getByRole('dialog')
  await checked.getByRole('button', { name: '记录', exact: true }).click()
  if (process.env.PLAN_WEBVIEW_CDP && process.env.PLAN_ADB) {
    require('node:child_process').execFileSync(process.env.PLAN_ADB, ['shell','input','keyevent','4'])
    await sheet.waitFor({state:'hidden'})
    await checked.getByRole('button', { name: '记录', exact: true }).click()
  }
  await sheet.getByRole('button', { name: '已完成', exact: true }).click()
  await page.getByRole('button', { name: '撤销', exact: true }).click()
  await checked.getByRole('button', { name: '记录', exact: true }).click()
  await sheet.getByRole('button', { name: '已完成', exact: true }).click()
  const recorded = center.locator('summary').filter({ hasText: '已记录' })
  await recorded.click()
  await checked.getByRole('button', { name: '查看记录', exact: true }).click()
  await sheet.getByRole('button', { name: '部分完成', exact: true }).click()
  await sheet.getByLabel('实际完成量').fill('11')
  await sheet.getByLabel('单位').fill('分钟')
  const note = sheet.getByLabel('备注或原因')
  await note.click()
  await note.fill('实际执行时间较短')
  assert(await note.evaluate(element => {
    const bounds = element.getBoundingClientRect()
    const viewport = window.visualViewport
    return bounds.top >= viewport.offsetTop - 1 && bounds.bottom <= viewport.offsetTop + viewport.height + 1
  }))
  await sheet.getByRole('button', { name: '保存记录', exact: true }).click()
  await checked.getByRole('button', { name: '查看记录', exact: true }).click()
  await sheet.getByRole('button', { name: '查看修改历史', exact: true }).click()
  await sheet.getByText('第 1 版 · 已完成', { exact: true }).waitFor()
  await sheet.getByText('第 2 版 · 部分完成', { exact: true }).waitFor()

  await sheet.getByRole('button', { name: '关闭' }).click()
  await center.getByRole('button', { name: '制定新计划', exact: true }).click()
  await center.getByRole('button', { name: '推荐计划模板', exact: true }).click()
  await center.getByRole('button', { name: /今天是否吃了蔬菜/ }).click()
  await center.getByRole('button', { name: '保存计划', exact: true }).click()
  const vegetables = center.locator('.plan-task').filter({ hasText: '今天是否吃了蔬菜' })
  await vegetables.getByRole('button', { name: '记录', exact: true }).click()
  await sheet.getByRole('button', { name: '否', exact: true }).click()
  await center.getByText('统计说明', { exact: true }).click()
  await center.getByText(/今日达标 0%/).waitFor()
  await center.getByRole('button', { name: '日历', exact: true }).click()
  assert.equal(await center.locator('.plan-calendar button').count(), 7)
  await center.getByRole('button', { name: '月', exact: true }).click()
  assert((await center.locator('.plan-calendar button').count()) >= 28)
  await center.locator('.plan-calendar .scheduled').first().click()
  await center.getByText('待执行').first().waitFor()
  assert.equal(await center.getByRole('button', { name: '完成', exact: true }).count(), 0)
  assert.equal(await center.getByRole('button', { name: '补录打卡', exact: true }).count(), 0)

  await center.getByRole('button', { name: '查看每周回顾' }).click()
  await center.getByRole('heading', { name: '每日记录趋势' }).waitFor()
  assert.equal(await center.locator('.weekly-days > div').count(), 7)
  await center.getByText('执行原因和备注', { exact: true }).click()
  await center.getByText(/实际执行时间较短/).waitFor()
  await center.getByRole('button', { name: '根据本周表现调整下周计划' }).click()
  const weeklyForm = center.locator('.weekly-draft form')
  await weeklyForm.getByLabel('计划名称').first().fill('下周执行安排')
  await weeklyForm.getByRole('button', { name: '确认并启用下周计划' }).click()
  await center.getByText(/已确认 .* 项计划，可在计划列表中打卡/).waitFor()
  await center.getByRole('button', { name: /返回日历/ }).click()

  await center.getByRole('button', { name: '我的计划', exact: true }).click()
  await center.getByRole('button', { name: '制定新计划', exact: true }).click()
  await center.getByRole('button', { name: 'AI 根据健康情况生成' }).click()
  await center.getByRole('radio', { name: /作息规律/ }).check()
  await center.getByRole('button', { name: '选择健康资料', exact: true }).click()
  await center.getByRole('button', { name: '填写执行偏好' }).click()
  assert.equal(await center.getByLabel('活动限制或近期不适').count(), 0)
  if (!process.env.PLAN_WEBVIEW_CDP) {
    await page.route('**/plan-wizard/drafts', route => route.abort(), {times: 1})
    await center.getByRole('button', { name: '使用本地建议' }).click()
    await center.getByRole('alert').waitFor()
    assert.equal(await center.getByLabel('执行周期').inputValue(), '7')
  }
  await center.getByRole('button', { name: '使用本地建议' }).click()
  await center.getByText('记录起床和就寝时间', { exact: true }).waitFor()
  await center.getByRole('button', { name: '添加自定义任务' }).click()
  await center.getByLabel('计划名称').last().fill('睡前记录')
  await center.getByLabel('我已核对任务和执行日期').check()
  await center.getByRole('button', { name: '确认并创建计划' }).click()
  await center.getByText(/已创建 2 项计划/).waitFor()
  await center.getByRole('button', { name: /返回我的计划/ }).click()
  await center.getByRole('button', { name: /记录起床和就寝时间/ }).waitFor()

  const created = center.locator('.plan-task').filter({ has: page.locator('strong').filter({ hasText: '睡前记录' }) })
  await created.getByRole('button', { name: '更多操作' }).click()
  await sheet.getByRole('button', { name: '暂停', exact: true }).click()
  await created.getByText(/作息 · 已暂停|健康记录 · 已暂停/).waitFor()
  await created.getByRole('button', { name: '更多操作' }).click()
  await sheet.getByRole('button', { name: '恢复', exact: true }).click()
  await created.getByText(/健康记录 · 进行中/).waitFor()

  for (const [width, height] of [[320, 640], [390, 780], [390, 360]]) {
    await page.setViewportSize({ width, height })
    const geometry = await page.evaluate(() => {
      const main = document.querySelector('.app-shell main')
      const nav = document.querySelector('.bottom-navigation')
      return {
        mainOverflow: main.scrollWidth > main.clientWidth,
        pageOverflow: document.documentElement.scrollWidth > innerWidth,
        overlaps: main.getBoundingClientRect().bottom > nav.getBoundingClientRect().top + 1,
        navButtons: nav.querySelectorAll('button').length,
      }
    })
    assert.deepEqual(geometry, { mainOverflow: false, pageOverflow: false, overlaps: false, navButtons: 4 })
  }
  await page.getByRole('button', { name: '切换家庭成员', exact: true }).click()
  await page.getByRole('dialog').getByRole('button', { name: '切换到妈妈', exact: true }).click()
  await center.getByText('这一天没有安排。', { exact: true }).waitFor()
  assert.equal(await center.getByRole('button', { name: /记录起床和就寝时间/ }).count(), 0)
  assert.deepEqual(errors, [])
}

;(async () => {
  if (process.env.PLAN_WEBVIEW_CDP) {
    const browser = await chromium.connectOverCDP(process.env.PLAN_WEBVIEW_CDP, { noDefaults: true })
    const page = browser.contexts()[0].pages()[0]
    assert.equal(new URL(page.url()).origin, new URL(base).origin)
    try { await verify(page); console.log('Android WebView plan workflow passed') }
    finally { await browser.close() }
    return
  }
  const browser = await chromium.launch({ channel: 'msedge', headless: !!process.env.PLAN_TEST_STORAGE_STATE })
  try {
    const page = await browser.newPage({ storageState: process.env.PLAN_TEST_STORAGE_STATE,
      viewport: { width: 390, height: 780 }, timezoneId: 'Asia/Shanghai',
      userAgent: 'Mozilla/5.0 (Linux; Android 15) AppleWebKit/537.36 Chrome/133.0.0.0 Mobile Safari/537.36 JiaheAndroid/0.3' })
    await verify(page)
    console.log('Plan UI passed: check-in, history, calendar, weekly, wizard, member isolation, 320–390 px and short viewport')
  } finally { await browser.close() }
})().catch(error => { console.error(error); process.exitCode = 1 })

