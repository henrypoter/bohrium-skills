// acad-review DSH 插件入口（ESM，免构建）。
// 职责：把随包 Skill "acad-review" 注册到 ctx.skills（仿官方 dsh-skill-badge 的 bundled provider 模式）。
// figkit 工具在 ./tool.js 单独成行，二者解耦：即使 tools 服务不可用，Skill 仍能被发现与加载。
// 插件卸载时由框架自动清理注册，无需手写 disposer。

import { readFile } from 'node:fs/promises'
import { fileURLToPath } from 'node:url'

export const name = 'acad-review'
export const inject = ['skills']

const SKILL_DIR = fileURLToPath(new URL('./skills/acad-review/', import.meta.url))
const SKILL_BODY = new URL('./skills/acad-review/SKILL.md', import.meta.url)
const PROVIDER_NAME = 'acad-review'
const SKILL_NAME = 'acad-review'
const DESCRIPTION =
  '可自我核对的学术审查工作台：核对引用支持与证据定位、审查方法学（设计/变量/检验/效能）、' +
  '审查论证逻辑（推理链/主张/严重度）、核查学术规范（署名/数据可用性/伦理/利益冲突）。' +
  '当用户要求学术审查、引用核验、方法学审查、稿件自查、同行评审辅助时使用。'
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
