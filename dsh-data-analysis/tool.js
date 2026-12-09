// data-analysis datakit 工具插件（独立成行：inject=['tools']，缺失时只影响这一行）。
// 把纯标准库引擎 scripts/datakit.py 暴露为模型可直接调用的 "datakit" 工具。

import { spawn } from 'node:child_process'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'

export const name = 'data-analysis-tool'
export const inject = ['tools']

const ENGINE = fileURLToPath(new URL('./skills/data-analysis/scripts/datakit.py', import.meta.url))

function runFigkit(args, cwd) {
  return new Promise((resolve) => {
    const child = spawn('python3', [ENGINE, ...args], {
      cwd: cwd || process.cwd(),
      env: { ...process.env, PYTHONIOENCODING: 'utf-8' },
      stdio: ['ignore', 'pipe', 'pipe'],
    })
    let out = ''
    let err = ''
    const cap = (s) => (s.length > 512 * 1024 ? s.slice(0, 512 * 1024) : s)
    child.stdout.on('data', (d) => { out = cap(out + d.toString('utf8')) })
    child.stderr.on('data', (d) => { err = cap(err + d.toString('utf8')) })
    child.on('error', (e) => resolve({ ok: false, detail: String(e), stdout: out }))
    child.on('close', (code) => {
      let parsed = null
      try { parsed = JSON.parse(out) } catch { /* 兜底保留原文 */ }
      resolve({ ok: true, exitCode: code, parsed, raw: parsed ? undefined : out, stderr: err || undefined })
    })
  })
}

export function apply(ctx) {
  // 运行时 require 宿主已解析的 dsh-tools（launcher 已包含），失败仅跳过工具注册。
  let defineTool
  try {
    // ESM 中无顶层 require；从宿主注入点解析已安装的 dsh-tools。
    defineTool = createRequire(import.meta.url)('@deepseek-ai/dsh-tools').defineTool
  } catch {
    ctx.logger?.warn?.('[data-analysis-tool] @deepseek-ai/dsh-tools not resolvable; tool not registered')
    return
  }
  ctx.tools.register(defineTool({
    name: 'datakit',
    description:
      'Run the data-analysis verification engine (pure Python stdlib). Commands: selftest | spec | stats | calibrate | render | vector | export | preflight | audit | gain | check (style|graph|text|diff|chain|vector|consistency|data|fidelity). Pass the CLI argument list, e.g. ["check","style","--config","style.json","a.svg"]. Returns the engine JSON envelope: status pass|violation|error with violations, unchecked, next_actions. Never treat unchecked as pass; on exit 2 follow next_actions for manual takeover.',
    parameters: {
      args: { type: 'array', items: { type: 'string' }, required: true,
        description: 'datakit CLI arguments in order (command first).' },
      cwd: { type: 'string', required: false,
        description: 'Working directory for relative paths.' },
    },
    output: {
      schema: { type: 'object' },
      render: (_a, v) => [{ type: 'text', text: JSON.stringify(v && v.parsed ? v.parsed : v, null, 2) }],
    },
    timeoutMs: 120000,
    isConcurrencySafe: () => true,
    async execute(a) {
      if (!Array.isArray(a.args) || !a.args.length || a.args.some((x) => typeof x !== 'string')) {
        throw new Error('datakit: args must be a non-empty string array')
      }
      const r = await runFigkit(a.args, a.cwd)
      if (!r.ok) {
        return { status: 'error', summary: 'datakit engine failed to start: ' + r.detail,
          metrics: {}, violations: [], unchecked: [],
          next_actions: ['python3 missing or engine path broken; do this step manually and record it in limits'],
          artifacts: [], sha256: {} }
      }
      return r.parsed || { status: 'error', summary: 'datakit returned non-JSON output',
        metrics: { raw: r.raw, stderr: r.stderr }, violations: [], unchecked: [],
        next_actions: ['inspect raw output and continue manually'], artifacts: [], sha256: {} }
    },
  }))
}
