import { spawnSync } from 'node:child_process'
import { cpSync, existsSync, lstatSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, symlinkSync, writeFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { runBrowserChecks } from './browser.mjs'

const driver = dirname(fileURLToPath(import.meta.url))
const workspace = dirname(driver)
const output = join(workspace, 'output')
const evidence = join(output, 'artifacts')
const dependencies = '/opt/template/node_modules'

function npmScript(command, workdir) {
  const result = spawnSync('npm', ['run', command], {
    cwd: workdir, encoding: 'utf8', maxBuffer: 1024 * 1024,
    env: { PATH: process.env.PATH, HOME: process.env.HOME, CI: 'true', npm_config_offline: 'true' },
  })
  const logs = [result.stdout, result.stderr, result.error?.message].filter(Boolean).join('\n')
  return { passed: result.status === 0, logs: [`$ npm run ${command}`, logs].join('\n').slice(-32000) }
}

function copyBuild(source, target) {
  let size = 0
  function inspect(directory) {
    for (const name of readdirSync(directory)) {
      const path = join(directory, name)
      const info = lstatSync(path)
      if (info.isDirectory()) inspect(path)
      else if (info.isFile()) size += info.size
      else throw new Error('Build output must consist of regular directories and files.')
      if (size > 32 * 1024 * 1024) throw new Error('Build output exceeded 32 MiB.')
    }
  }
  if (!lstatSync(source).isDirectory() || !lstatSync(join(source, 'index.html')).isFile()) {
    throw new Error('Build did not produce a preview index.')
  }
  inspect(source)
  cpSync(source, target, { recursive: true, errorOnExist: true, force: false })
}

function notRun(plan, reason) {
  return plan.checks.map((check) => ({ id: check.id, status: 'not_run', observed: reason, files: [] }))
}

async function run(plan) {
  const report = { build: { status: 'not_run', logs: '' }, checks: [], findings: [], artifacts: [] }
  if (!existsSync(dependencies)) {
    const reason = 'Template dependencies are missing from the runner image.'
    return { ...report, build: { status: 'not_run', logs: reason }, checks: notRun(plan, reason), findings: [reason] }
  }

  const scratch = mkdtempSync(join(tmpdir(), 'devloop-'))
  try {
    const project = join(scratch, 'project')
    cpSync(join(workspace, 'project'), project, { recursive: true })
    symlinkSync(dependencies, join(project, 'node_modules'), 'dir')
    const types = npmScript('typecheck', project)
    const bundle = types.passed ? npmScript('build', project) : null
    report.build = { status: bundle?.passed ? 'passed' : 'failed', logs: [types.logs, bundle?.logs].filter(Boolean).join('\n') }
    const dist = join(output, 'dist')
    if (report.build.status === 'passed') {
      try {
        copyBuild(join(project, 'dist'), dist)
      } catch (error) {
        report.build.status = 'failed'
        report.build.logs += `\n${error.message}`
      }
    }
    writeFileSync(join(evidence, 'build.txt'), report.build.logs)
    report.artifacts.push('build.txt')
    if (report.build.status === 'failed') {
      const reason = 'Type check or Vite build failed.'
      report.checks = notRun(plan, reason).map((check) => ({ ...check, files: ['build.txt'] }))
      report.findings.push(reason)
      return report
    }

    try {
      const requireDriver = createRequire('/opt/runner/package.json')
      const { chromium } = requireDriver(requireDriver.resolve('playwright', { paths: ['/opt/runner', '/opt/template'] }))
      const browser = await runBrowserChecks(dist, plan, evidence, chromium)
      report.checks = browser.checks
      report.findings.push(...browser.findings)
      report.artifacts.push(...browser.artifacts)
    } catch (error) {
      const reason = 'Playwright could not complete the isolated browser run.'
      const detail = (error instanceof Error ? `${error.name}: ${error.message}` : String(error)).slice(0, 8000)
      const diagnostic = detail ? `${reason} ${detail}` : reason
      const filename = 'browser-error.txt'
      writeFileSync(join(evidence, filename), diagnostic)
      report.checks = notRun(plan, reason).map((check) => ({ ...check, files: [filename] }))
      report.findings.push(diagnostic)
      report.artifacts.push(filename)
    }
    return report
  } finally {
    rmSync(scratch, { recursive: true, force: true })
  }
}

mkdirSync(evidence, { recursive: true })
const plan = JSON.parse(readFileSync(join(driver, 'test-plan.json'), 'utf8'))
const result = await run(plan)
writeFileSync(join(output, 'result.json'), JSON.stringify(result))
