// lit-search DSH 插件入口（ESM，免构建）。
// 职责：把随包 Skill "lit-search" 注册到 ctx.skills（仿官方 dsh-skill-badge 的 bundled provider 模式）。
// figkit 工具在 ./tool.js 单独成行，二者解耦：即使 tools 服务不可用，Skill 仍能被发现与加载。
// 插件卸载时由框架自动清理注册，无需手写 disposer。

import { readFile } from 'node:fs/promises'
import { fileURLToPath } from 'node:url'

export const name = 'lit-search'
export const inject = ['skills']

const SKILL_DIR = fileURLToPath(new URL('./skills/lit-search/', import.meta.url))
const SKILL_BODY = new URL('./skills/lit-search/SKILL.md', import.meta.url)
const PROVIDER_NAME = 'lit-search'
const SKILL_NAME = 'lit-search'
const DESCRIPTION =
  '可自我核对的文献检索与馆藏管理工作台：核对筛选判定依据、覆盖率与漏检分类、' +
  '多库去重与来源回溯、质量分级、专利同族与法律状态、入库哈希、分类幂等、问答引用回链。' +
  '当用户要求系统综述筛选、多库检索核对、文献质量评价、专利检索、文献库整理时使用。'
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
