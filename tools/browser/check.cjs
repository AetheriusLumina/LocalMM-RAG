// 手工登录，由脚本继续检查网页。只读当前知识库，会新建一场练习对话。
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')

function localOrigin(value) {
  const url = new URL(value)
  if (url.protocol !== 'http:' || !/^127\.\d+\.\d+\.\d+$/.test(url.hostname)
      || url.username || url.password || url.search || url.hash || url.pathname !== '/')
    throw new Error('请只提供本机回环地址和端口')
  return url.origin
}

async function check(page, value) {
  const origin = localOrigin(value)
  assert.equal(page.url(), origin + '/localmm/chat', '请先在本机测试账号打开聊天页')
  const button = name => page.getByRole('button', { name, exact: true })
  await button('添加资料或附件').waitFor({timeout: 30000})
  const source = fs.readFileSync(path.resolve(__dirname, '../../examples/weather-station/field.md'))
  const api = await page.request.get(origin + '/localmm/api/library', {maxRedirects: 0})
  assert.equal(api.status(), 200, '先确认配对账号已登录')
  const library = await api.json()
  const permitted = ['野外观测手册', '观测交接单']
  assert.ok(library.books.length && library.books.every(b => permitted.includes(b.title)),
    '请在只含原创示例的独立资料库运行')
  await button('回答设置').click()
  const local = page.getByRole('checkbox', {name: /仅本地回答/})
  await local.check()
  assert.ok(await local.isChecked())
  await page.keyboard.press('Escape')
  const boxes = page.locator('aside fieldset').first().getByRole('checkbox')
  if (!await boxes.first().isVisible()) await button('提问范围').first().click()
  const target = page.locator('aside fieldset').first().getByRole('checkbox', {name:/野外观测手册/})
  await target.check()
  for (let i=0; i<await boxes.count(); i++) {
    const box = boxes.nth(i)
    if (!await box.evaluate(el => (el.closest('label')?.innerText || el.ariaLabel || '').includes('野外观测手册')))
      await box.uncheck()
  }
  assert.ok(await target.isChecked())
  const answer = page.getByTestId('chat-answer-container-inner')
  assert.equal(await answer.count(), 0, '请先开启空白对话')
  const input = page.locator('textarea[placeholder]:visible')
  await input.fill('请根据手册解释两个站的降水量为什么可以比较，算一下两站相差多少，列出公式、单位和依据。')
  const start = Date.now()
  await page.locator('[role=group] button:has(.i-ri-send-plane-2-fill)').click()
  const link = answer.first().getByRole('link', {name:/原始\s*MD/i}).first()
  await link.waitFor({timeout: 360000})
  const url = new URL(await link.getAttribute('href'), origin)
  assert.equal(url.origin, origin)
  const original = await page.request.get(url.href, {maxRedirects: 0})
  assert.equal(original.status(), 200)
  assert.ok((await original.body()).equals(source), '原件不同，请确认用的是未改写的 field.md')
  console.log('已显示原件链接，取回文件逐字节一致。至下载核验用时', Date.now()-start, '毫秒。')
}

module.exports = {check, localOrigin}
if (require.main === module) {
  const value = process.argv[2]
  if (!value) {
    console.log('用法　node check.cjs http://127.0.0.1　仅供隔离示例库')
  } else {
    const origin = localOrigin(value)
    const {chromium} = require('playwright')
    const readline = require('node:readline/promises')
    ;(async () => {
      const browser = await chromium.launch({channel: 'msedge', headless: false})
      const terminal = readline.createInterface({input:process.stdin,output:process.stdout})
      try {
        const page = await browser.newPage({locale:'zh-CN'})
        await page.goto(origin)
        await terminal.question('请在该窗口登录独立测试账号，完成配对与示例导入后按回车。')
        await page.goto(origin + '/localmm/chat', {waitUntil:'domcontentloaded'})
        await check(page, origin)
        await terminal.question('请自己检查答案、单位和原文。按回车退出。')
      } finally {
        terminal.close()
        await browser.close()
      }
    })().catch(() => { console.error('检查未完成。核对账号、聊天入口、示例范围、服务状态和原始 MD 链接。'); process.exitCode = 1 })
  }
}
