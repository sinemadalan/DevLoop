// Host setup: npm install --no-save --no-package-lock playwright@1.66.0
// Run: node scripts/integration_smoke.mjs
// DEVLOOP_WORKER_PID may point to the local dev worker to make SSE reload deterministic.
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { mkdir } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
import { resolve } from 'node:path';
import { chromium } from 'playwright';

const frontend = process.env.DEVLOOP_FRONTEND_URL ?? 'http://localhost:5173';
const api = process.env.VITE_API_BASE_URL ?? 'http://localhost:8000';
const preview = process.env.DEVLOOP_PREVIEW_URL ?? 'http://localhost:8001';
const output = resolve(process.env.DEVLOOP_SCREENSHOT_DIR ??
  fileURLToPath(new URL('../docs/demo/integration/', import.meta.url)));
const workerPid = process.env.DEVLOOP_WORKER_PID ? Number(process.env.DEVLOOP_WORKER_PID) : null;

if (workerPid !== null) {
  assert(Number.isInteger(workerPid) && workerPid > 1, 'Invalid DEVLOOP_WORKER_PID');
  const command = execFileSync('ps', ['-p', String(workerPid), '-o', 'command='], { encoding: 'utf8' });
  assert.match(command, /(?:^|\s)-m app\.worker(?:\s|$)/, 'PID must be a DevLoop worker');
}

await mkdir(output, { recursive: true });
const browser = await chromium.launch({
  channel: process.env.DEVLOOP_BROWSER_CHANNEL ?? 'chrome',
  headless: true,
});
const page = await browser.newPage({ acceptDownloads: true, viewport: { width: 1550, height: 1000 } });
page.setDefaultTimeout(6500);

const consoleProblems = [];
const responses = [];
const frontendFindings = [];
page.on('console', message => {
  if (message.type() === 'error' || message.type() === 'warning') {
    consoleProblems.push({ text: message.text(), url: message.location().url });
  }
});
page.on('pageerror', error => consoleProblems.push({ text: error.message, url: page.url() }));
page.on('response', response => {
  if (response.url().startsWith(api) || response.url().startsWith(preview)) {
    responses.push({ url: response.url(), status: response.status(), method: response.request().method() });
  }
});

await page.addInitScript(() => {
  window.integrationEvents = [];
  const BrowserEventSource = window.EventSource;
  window.EventSource = class extends BrowserEventSource {
    constructor(...args) {
      super(...args);
      this.addEventListener('progress', event => {
        window.integrationEvents.push(JSON.parse(event.data));
      });
    }
  };
});

const results = [];
let projectId;
let initialRun;
let firstVersion;
let secondVersion;
let paused = false;

function resumeWorker() {
  if (paused) {
    process.kill(workerPid, 'SIGCONT');
    paused = false;
  }
}

async function step(name, screenshot, verify) {
  const result = { name, status: 'PASS', screenshot };
  try {
    result.detail = await verify();
  } catch (error) {
    result.status = 'FAIL';
    result.detail = String(error.message ?? error).split('\n').slice(0, 9).join('\n');
  }
  await page.screenshot({ path: resolve(output, screenshot), fullPage: true, animations: 'disabled' });
  results.push(result);
  console.log(name + ' ' + result.status + ' ' + (result.detail ?? ''));
}

async function fromApi(path) {
  const response = await page.request.get(api + path);
  assert.equal(response.status(), 200, path);
  return response.json();
}

async function createRun(prompt) {
  assert(projectId, 'Project creation did not complete');
  const accepted = page.waitForResponse(response =>
    response.url() === api + '/projects/' + projectId + '/runs' && response.request().method() === 'POST');
  await page.getByRole('textbox', { name: 'İstek', exact: true }).fill(prompt);
  await page.getByRole('button', { name: 'Gönder', exact: true }).click();
  const response = await accepted;
  assert.equal(response.status(), 202, await response.text());
  return (await response.json()).run_id;
}

async function complete(runId) {
  await page.getByRole('status').getByText('Tamamlandı', { exact: true }).waitFor();
  const run = await fromApi('/runs/' + runId);
  assert.equal(run.status, 'completed');
  assert.equal(run.mode, 'recorded');
  assert(run.latest_version_id);
  return run;
}

const consolePolicyErrors = () => consoleProblems.filter(entry =>
  /CORS policy|Content Security Policy|frame-ancestors|Access-Control-Allow-Origin|cross-origin request blocked/i.test(entry.text));

try {
  await page.goto(frontend, { waitUntil: 'domcontentloaded' });

  await step('Proje oluşturma', '01-project.png', async () => {
    await page.locator('header').getByText('API', { exact: true }).waitFor();
    const created = page.waitForResponse(response =>
      response.url() === api + '/projects' && response.request().method() === 'POST');
    await page.getByRole('button', { name: 'Proje oluştur', exact: true }).click();
    await page.getByRole('textbox', { name: 'Proje adı' }).fill('Entegrasyon · Gün 1');
    await page.getByRole('button', { name: 'Oluştur', exact: true }).click();
    const response = await created;
    assert.equal(response.status(), 201);
    projectId = (await response.json()).id;
    await page.locator('.project.active').filter({ hasText: 'Entegrasyon · Gün 1' }).waitFor();
    return 'HTTP 201 ' + projectId;
  });

  await step('İstek ve SSE', '02-run-sse.png', async () => {
    initialRun = await createRun('Koyu temalı etkinlik keşfi oluştur. Detay, favoriler ve kategori filtresi ekle.');
    const run = await complete(initialRun);
    firstVersion = run.latest_version_id;
    const statuses = await page.evaluate(id =>
      window.integrationEvents.filter(event => event.run_id === id).map(event => event.status), initialRun);
    assert.deepEqual(statuses, ['queued', 'planning', 'testing', 'completed']);
    await page.locator('.timeline').getByText("Fixture build'i tamamlandı.", { exact: true }).waitFor();
    return 'HTTP 202, ' + statuses.join(' → ') + ', mode=recorded';
  });

  await step('8001 önizleme', '03-preview.png', async () => {
    assert(firstVersion, 'First version is unavailable');
    const previewEndpoint = api + '/versions/' + firstVersion + '/preview';
    const attempts = responses.filter(response => response.url === previewEndpoint);
    const initiallyBlocked = attempts.at(-1)?.status === 409;
    if (initiallyBlocked) {
      const { items } = await fromApi('/projects/' + projectId + '/versions');
      assert.equal(items.find(version => version.id === firstVersion)?.preview_available, true);
      const screenshot = '03a-preview-before-ready.png';
      await page.screenshot({ path: resolve(output, screenshot), fullPage: true, animations: 'disabled' });
      frontendFindings.push({
        file: 'frontend/src/Versions.tsx:274',
        contract: 'contracts/api.md:194,253',
        expected: 'Mount the preview when preview_available is true, or retry after PREVIEW_NOT_READY.',
        observed: 'The only initial iframe request returned HTTP 409. The iframe stayed blank after the version became ready.',
        screenshot,
      });
      await page.getByRole('button', { name: 'Kod', exact: true }).click();
      await page.getByRole('button', { name: 'Önizleme', exact: true }).click();
    }
    const frameTitle = 'Uygulama önizlemesi';
    const heading = page.frameLocator('iframe[title="' + frameTitle + '"]').getByRole('heading', {
      name: 'Etkinlikleri keşfet', exact: true,
    });
    try {
      await heading.waitFor();
    } catch (error) {
      const blocked = consolePolicyErrors();
      if (blocked.length) throw new Error(blocked.map(entry => entry.text).join('\n'));
      throw error;
    }
    const frame = page.frames().find(candidate => candidate.url() === preview + '/v/' + firstVersion + '/');
    assert(frame, 'Preview iframe did not reach the 8001 origin');
    assert.equal(await frame.locator('section.grid article').count(), 3);
    assert.deepEqual(consolePolicyErrors(), []);
    return frame.url() + ' · 3 kart · CSP/CORS hatası yok'
      + (initiallyBlocked ? ' · Önizleme sekmesi yeniden açıldı' : '');
  });

  await step('Dosya ağacı ve içerik', '04-source.png', async () => {
    assert(firstVersion, 'First version is unavailable');
    await page.getByRole('button', { name: 'Kod', exact: true }).click();
    await page.getByRole('button', { name: 'src/App.tsx', exact: true }).click();
    await page.locator('pre').filter({ hasText: "import { createRoot } from 'react-dom/client'" }).waitFor();
    return 'src/App.tsx görüntülendi';
  });

  await step('Test raporu', '05-report.png', async () => {
    assert(firstVersion, 'First version is unavailable');
    await page.getByRole('button', { name: 'Test raporu', exact: true }).click();
    await page.getByText('FIXTURE MODE — model kullanılmadı', { exact: true }).waitFor();
    await page.locator('.version-caption').filter({ hasText: 'recorded' }).waitFor();
    const report = await fromApi('/versions/' + firstVersion + '/report');
    assert.equal(report.mode, 'recorded');
    assert(report.checks.length > 0);
    assert(report.checks.every(check => check.status === 'not_run'));
    assert.equal(await page.locator('summary').filter({ hasText: /Çalıştırılmadı/ }).count(), report.checks.length);
    return 'mode=recorded, ' + report.checks.length + ' checks=not_run';
  });

  await step('Rozet revizyonu ve diff', '06-revision-diff.png', async () => {
    assert(firstVersion, 'No initial version to revise');
    const revision = await complete(await createRun('Etkinlik kartlarına tarih rozeti ekle.'));
    secondVersion = revision.latest_version_id;
    assert.notEqual(secondVersion, firstVersion);
    await page.locator('.history').getByRole('button', { name: /^v2\b/ }).click();
    await page.getByRole('button', { name: 'Farklar', exact: true }).click();
    await page.getByRole('heading', { name: 'src/dateBadge.ts', exact: true }).waitFor();
    await page.locator('pre').filter({ hasText: '+export const showDateBadge = true;' }).waitFor();
    const diff = await fromApi('/versions/' + secondVersion + '/diff');
    assert.equal(diff.base_version_id, firstVersion);
    assert.deepEqual(diff.modified, ['src/dateBadge.ts']);
    return 'v2 · src/dateBadge.ts: false → true';
  });

  await step('ZIP indirme', '07-export.png', async () => {
    assert(secondVersion, 'Revision version is unavailable');
    const pending = page.waitForEvent('download');
    await page.getByRole('link', { name: 'ZIP indir', exact: true }).click();
    const download = await pending;
    assert.match(download.suggestedFilename(), /^devloop-.+-v2-not_run\.zip$/);
    assert.equal(await download.failure(), null);
    const manifest = JSON.parse(execFileSync('python3', [
      '-c', 'from zipfile import ZipFile; import sys; print(ZipFile(sys.argv[1]).read("DEVLOOP_VERSION.json").decode())',
      await download.path(),
    ], { encoding: 'utf8' }));
    assert.equal(manifest.version_id, secondVersion);
    assert.equal(manifest.base_version_id, firstVersion);
    assert.equal(manifest.mode, 'recorded');
    return download.suggestedFilename() + ' · manifest v2 ile eşleşti';
  });

  await step('SSE yenileme ve devam', '08-sse-resume.png', async () => {
    if (workerPid !== null) {
      process.kill(workerPid, 'SIGSTOP');
      paused = true;
    }
    try {
      const runId = await createRun('Tarih rozetini koru ve SSE yenilemeyi doğrula.');
      const before = await page.waitForFunction(id => {
        const events = window.integrationEvents.filter(event => event.run_id === id);
        return events.length && events.at(-1).status !== 'completed' ? events.at(-1).seq : false;
      }, runId);
      const cursor = await before.jsonValue();
      const reconnect = page.waitForRequest(request => {
        const url = new URL(request.url());
        return url.href.startsWith(api + '/runs/' + runId + '/events')
          && url.searchParams.get('after_seq') === String(cursor);
      });
      await page.reload({ waitUntil: 'domcontentloaded' });
      const stream = await reconnect;
      const opened = await stream.response();
      assert.equal(opened.status(), 200);
      resumeWorker();
      await complete(runId);
      const events = await page.evaluate(id =>
        window.integrationEvents.filter(event => event.run_id === id), runId);
      assert(events.length > 0);
      assert.equal(events.at(-1).status, 'completed');
      assert.deepEqual(events.map(event => event.seq), events.map((_, index) => cursor + index + 1));
      return 'after_seq=' + cursor + ' → ' + events.map(event => event.seq).join(', ') + ' → completed';
    } finally {
      resumeWorker();
    }
  });
} finally {
  resumeWorker();
  await browser.close();
}

console.log(JSON.stringify({
  results, frontendFindings, consoleProblems, policyErrors: consolePolicyErrors(), responses,
}, null, 2));
if (results.some(result => result.status === 'FAIL') || consolePolicyErrors().length) process.exitCode = 1;
