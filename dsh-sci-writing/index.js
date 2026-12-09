// sci-writing DSH 插件入口（ESM，免构建）。
// 职责：把随包 Skill "sci-writing" 注册到 ctx.skills（仿官方 dsh-skill-badge 的 bundled provider 模式）。
// figkit 工具在 ./tool.js 单独成行，二者解耦：即使 tools 服务不可用，Skill 仍能被发现与加载。
// 插件卸载时由框架自动清理注册，无需手写 disposer。

import { readFile } from 'node:fs/promises'
import { fileURLToPath } from 'node:url'

export const name = 'sci-writing'
export const inject = ['skills']

const SKILL_DIR = fileURLToPath(new URL('./skills/sci-writing/', import.meta.url))
const SKILL_BODY = new URL('./skills/sci-writing/SKILL.md', import.meta.url)
const PROVIDER_NAME = 'sci-writing'
const SKILL_NAME = 'sci-writing'
const DESCRIPTION =
  '可自我核对的学术写作工作台：核对改写保真（数字/否定/强度/引用不漂移）、' +
  'AI 特征语境判别（功能句不误伤）、冗余防御性表达检测、LaTeX 源与编译诊断、中英术语一致性。' +
  '当用户要求论文改写核对、保真校验、冗余清理、LaTeX 排错、术语统一时使用。'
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
