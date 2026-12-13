import { createReadStream, existsSync, statSync, writeFileSync } from 'node:fs'
import { createServer } from 'node:http'
import { join, extname, resolve, sep } from 'node:path'
import { setTimeout as delay } from 'node:timers/promises'

const PREFIX = '/v/runner/'
const VIEWPORTS = { mobile: { width: 390, height: 844 }, desktop: { width: 1440, height: 900 } }
const ASSERTIONS = new Set(['visible', 'role', 'text', 'count', 'columns', 'no_overflow', 'no_overlap', 'focus'])
const MIME = {
  '.html': 'text/html; charset=utf-8', '.js': 'text/javascript', '.css': 'text/css',
  '.json': 'application/json', '.png': 'image/png', '.svg': 'image/svg+xml', '.txt': 'text/plain',
}

class PlanActionError extends Error {}

function routeURL(base, route) {
  if (typeof route !== 'string' || !/^#?\/(?!\/)/.test(route) || route.includes('\\')) {
    throw new PlanActionError('A navigation action must specify a route under the preview.')
  }
  const url = new URL(route.startsWith('#') ? route : route.slice(1), base)
  if (!url.href.startsWith(base)) throw new PlanActionError('The route leaves the preview.')
  return url.href
}

function serve(dist) {
  const root = resolve(dist)
  return createServer((request, response) => {
    if (!['GET', 'HEAD'].includes(request.method)) { response.writeHead(405).end(); return }
    try {
      const pathname = decodeURIComponent(new URL(request.url, 'http://localhost').pathname)
      if (!pathname.startsWith(PREFIX)) { response.writeHead(404).end(); return }
      const target = resolve(root, pathname.slice(PREFIX.length))
      if (target !== root && !target.startsWith(root + sep)) { response.writeHead(404).end(); return }
      const isFile = existsSync(target) && statSync(target).isFile()
      const fallback = !extname(target) && request.headers.accept?.includes('text/html')
      if (!isFile && target !== root && !fallback) { response.writeHead(404).end(); return }
      const file = isFile ? target : join(root, 'index.html')
      response.writeHead(200, { 'Content-Type': MIME[extname(file)] ?? 'application/octet-stream' })
      if (request.method === 'HEAD') response.end()
      else createReadStream(file).on('error', () => response.destroy()).pipe(response)
    } catch {
      response.writeHead(400).end()
    }
  })
}

async function countElements(locator, expected) {
  const deadline = Date.now() + 3500
  let count = await locator.count()
  while (count !== expected && Date.now() < deadline) {
    await delay(100)
    count = await locator.count()
  }
  if (count !== expected) throw new Error(`Expected ${expected} matching elements, saw ${count}.`)
  return `Matched ${count} elements.`
}

function requireString(action, field) {
  if (typeof action[field] !== 'string' || !action[field].length) {
    throw new PlanActionError(`Action ${action.type} requires ${field}.`)
  }
  return action[field]
}

async function perform(page, base, action) {
  if (!action || typeof action !== 'object') throw new PlanActionError('Invalid action.')
  const locate = () => page.locator(requireString(action, 'selector'))
  switch (action.type) {
    case 'open': await page.goto(routeURL(base, action.route)); return 'Route opened.'
    case 'reload': await page.reload(); return 'Page reloaded.'
    case 'click': await locate().first().click(); return 'Element clicked.'
    case 'fill': {
      if (typeof action.value !== 'string') throw new PlanActionError('Fill requires a text value.')
      await locate().first().fill(action.value)
      return 'Field filled.'
    }
    case 'select': {
      if (typeof action.value !== 'string') throw new PlanActionError('Select requires a text value.')
      await locate().first().selectOption(action.value)
      return 'Option selected.'
    }
    case 'press': await page.keyboard.press(requireString(action, 'key')); return 'Key pressed.'
    case 'visible': await locate().first().waitFor({ state: 'visible' }); return 'Element is visible.'
    case 'role': {
      await page.getByRole(requireString(action, 'role'), { name: requireString(action, 'name'), exact: true }).waitFor()
      return 'Accessible role and name matched.'
    }
    case 'text': {
      const target = locate().filter({ hasText: requireString(action, 'value') })
      await target.first().waitFor({ state: 'visible' })
      return `Visible text: ${(await target.first().innerText()).slice(0, 180)}.`
    }
    case 'count': {
      if (!Number.isInteger(action.value) || action.value < 0) throw new PlanActionError('Count requires a nonnegative integer.')
      return countElements(locate(), action.value)
    }
    case 'columns': {
      if (!Number.isInteger(action.value) || action.value <= 0) throw new PlanActionError('Columns requires a positive integer.')
      const columns = await locate().evaluate((grid) => new Set(Array.from(grid.children)
        .filter((item) => item.getClientRects().length)
        .map((item) => Math.round(item.getBoundingClientRect().left))).size)
      if (columns !== action.value) throw new Error(`Expected ${action.value} columns, measured ${columns}.`)
      return `Measured ${columns} columns.`
    }
    case 'no_overflow': {
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)
      if (overflow > 1) throw new Error(`Measured ${overflow}px horizontal overflow.`)
      return 'No horizontal overflow.'
    }
    case 'no_overlap': {
      await locate().first().waitFor({ state: 'visible' })
      const overlaps = await locate().evaluateAll((elements) => {
        const rects = elements.map((element) => element.getBoundingClientRect()).filter((rect) => rect.width && rect.height)
        return rects.some((a, index) => rects.slice(index + 1).some((b) =>
          Math.min(a.right, b.right) - Math.max(a.left, b.left) > 1 &&
          Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 1))
      })
      if (overlaps) throw new Error('Selected elements overlap.')
      return 'Selected elements do not overlap.'
    }
    case 'focus': {
      if (!await locate().first().evaluate((element) => element.ownerDocument.activeElement === element)) {
        throw new Error('Expected element did not receive keyboard focus.')
      }
      return 'Element has keyboard focus.'
    }
    default: throw new PlanActionError('The runner does not support this action.')
  }
}

async function makePage(browser, base, viewport) {
  const context = await browser.newContext({ viewport, serviceWorkers: 'block', acceptDownloads: false })
  await context.route('**/*', (route) => route.request().url().startsWith(base) ? route.continue() : route.abort())
  const page = await context.newPage()
  page.setDefaultTimeout(3500)
  page.setDefaultNavigationTimeout(6000)
  const errors = []
  page.on('pageerror', (error) => errors.push(`Page error: ${error.message}`))
  page.on('console', (message) => { if (message.type() === 'error') errors.push(`Console: ${message.text()}`) })
  page.on('response', (response) => {
    if (response.status() >= 400 && response.url().startsWith(base)) errors.push(`HTTP ${response.status()}: ${response.url()}`)
  })
  return { page, context, errors }
}

async function runCheck(browser, base, check, label, directory) {
  const files = []
  if (!Array.isArray(check.actions) || !check.actions.length) {
    return { id: check.id, status: 'not_run', observed: 'No executable browser actions were supplied.', files }
  }
  const viewport = VIEWPORTS[check.viewport ?? 'desktop']
  if (!Object.hasOwn(VIEWPORTS, check.viewport ?? 'desktop')) {
    return { id: check.id, status: 'not_run', observed: 'The viewport is unsupported.', files }
  }
  const { page, context, errors } = await makePage(browser, base, viewport)
  const observations = []
  let status = 'passed'
  try {
    await page.goto(base)
    for (const action of check.actions) observations.push(await perform(page, base, action))
    if (check.method === 'visual_review') {
      status = 'review_required'
    } else if (!check.actions.some((action) => ASSERTIONS.has(action.type))) {
      status = 'not_run'
      observations.push('No browser assertion was supplied.')
    }
  } catch (error) {
    status = error instanceof PlanActionError ? 'not_run' : 'failed'
    observations.push(error.message)
  } finally {
    const name = `${label}.png`
    if (await capture(page, directory, name)) files.push(name)
    await context.close()
  }
  if (status === 'review_required') {
    if (files.length) observations.push('Screenshot captured for visual review.')
    else {
      status = 'not_run'
      observations.push('Could not capture a screenshot for visual review.')
    }
  }
  if (errors.length) {
    status = 'failed'
    observations.push(...errors.slice(0, 4))
  }
  const log = `${label}.txt`
  writeFileSync(join(directory, log), observations.join('\n').slice(0, 16000))
  files.push(log)
  return { id: check.id, status, observed: observations.join(' ').slice(0, 500), files }
}

async function capture(page, directory, name) {
  try {
    await page.screenshot({ path: join(directory, name), animations: 'disabled', timeout: 4000 })
    return true
  } catch {
    return false
  }
}

export async function runBrowserChecks(dist, plan, directory, chromium, launchOptions = {}) {
  const server = serve(dist)
  await new Promise((ready, failed) => server.once('error', failed).listen(0, '127.0.0.1', ready))
  const base = `http://127.0.0.1:${server.address().port}${PREFIX}`
  let browser
  try {
    browser = await chromium.launch({ headless: true, chromiumSandbox: true, ...launchOptions })
    const checks = []
    const findings = []
    const artifacts = []
    for (const [name, viewport] of Object.entries(VIEWPORTS)) {
      const { page, context, errors } = await makePage(browser, base, viewport)
      try {
        await page.goto(base)
        const filename = `overview-${name}.png`
        if (await capture(page, directory, filename)) artifacts.push(filename)
        else findings.push(`Could not capture the ${name} screenshot.`)
        findings.push(...errors.map((error) => `${name}: ${error.slice(0, 350)}`))
      } catch (error) {
        findings.push(`${name} preview: ${error.message.slice(0, 350)}`)
      } finally {
        await context.close()
      }
    }
    for (const [index, check] of plan.checks.entries()) {
      const observation = await runCheck(browser, base, check, `check-${index + 1}`, directory)
      checks.push(observation)
      artifacts.push(...observation.files)
      if (observation.status !== 'passed') findings.push(`${check.requirement_id}: ${observation.observed}`)
    }
    return { checks, findings, artifacts }
  } finally {
    try { await browser?.close() } finally { server.close() }
  }
}
