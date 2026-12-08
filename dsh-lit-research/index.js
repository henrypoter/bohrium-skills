// lit-research DSH 插件入口（ESM，免构建）。
// 职责：把随包 Skill "lit-research" 注册到 ctx.skills（仿官方 dsh-skill-badge 的 bundled provider 模式）。
// figkit 工具在 ./tool.js 单独成行，二者解耦：即使 tools 服务不可用，Skill 仍能被发现与加载。
// 插件卸载时由框架自动清理注册，无需手写 disposer。

import { readFile } from 'node:fs/promises'
import { fileURLToPath } from 'node:url'

export const name = 'lit-research'
export const inject = ['skills']

const SKILL_DIR = fileURLToPath(new URL('./skills/lit-research/', import.meta.url))
const SKILL_BODY = new URL('./skills/lit-research/SKILL.md', import.meta.url)
const PROVIDER_NAME = 'lit-research'
const SKILL_NAME = 'lit-research'
const DESCRIPTION =
  '可自我核对的深度研究与文献综述工作台：把研究问题拆成可独立检索的子问题并规划检索、' +
  '对文献做两轮筛选与质量评价、把每条结论回链到具体文献段落、分析研究趋势、评估选题创新性。' +
  '当用户要求深度研究、文献综述、系统性综述、趋势分析、选题评估、证据核对时使用。'
const INVOCATION = { modelInvocable: true, userInvocable: true }
const RESOURCE_BASE = { kind: 'directory', path: SKILL_DIR }

const CANDIDATE = {
  name: SKILL_NAME,
  description: DESCRIPTION,
  invocation: INVOCATION,
  provider: PROVIDER_NAME,
  source: 'bundled',
  resourceBase: RESOURCE_BASE,
  rank: 600,
  locator: SKILL_BODY,
}

const provider = {
  name: PROVIDER_NAME,
  list: () => Promise.resolve([CANDIDATE]),
  async get() {
    return {
      name: CANDIDATE.name,
      description: CANDIDATE.description,
      invocation: CANDIDATE.invocation,
      provider: CANDIDATE.provider,
      source: CANDIDATE.source,
      resourceBase: CANDIDATE.resourceBase,
      content: await readFile(SKILL_BODY, 'utf8'),
    }
  },
}

export function apply(ctx) {
  ctx.skills.registerProvider(() => provider)
}
