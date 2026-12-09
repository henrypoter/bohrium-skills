// exp-design DSH 插件入口（ESM，免构建）。
// 职责：把随包 Skill "exp-design" 注册到 ctx.skills（仿官方 dsh-skill-badge 的 bundled provider 模式）。
// figkit 工具在 ./tool.js 单独成行，二者解耦：即使 tools 服务不可用，Skill 仍能被发现与加载。
// 插件卸载时由框架自动清理注册，无需手写 disposer。

import { readFile } from 'node:fs/promises'
import { fileURLToPath } from 'node:url'

export const name = 'exp-design'
export const inject = ['skills']

const SKILL_DIR = fileURLToPath(new URL('./skills/exp-design/', import.meta.url))
const SKILL_BODY = new URL('./skills/exp-design/SKILL.md', import.meta.url)
const PROVIDER_NAME = 'exp-design'
const SKILL_NAME = 'exp-design'
const DESCRIPTION =
  '可自我核对的实验方案设计工作台：核对方案结构完整性、按检查项体系审查可行性、' +
  '核验设备材料资源与伦理安全、在真实可行域内优化参数、核对结果解读的趋势与原因候选。' +
  '当用户要求实验方案设计、方案审查、参数优化、实验结果解读时使用。'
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
