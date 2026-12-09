// paper-reader DSH 插件入口（ESM，免构建）。
// 职责：把随包 Skill "paper-reader" 注册到 ctx.skills（仿官方 dsh-skill-badge 的 bundled provider 模式）。
// figkit 工具在 ./tool.js 单独成行，二者解耦：即使 tools 服务不可用，Skill 仍能被发现与加载。
// 插件卸载时由框架自动清理注册，无需手写 disposer。

import { readFile } from 'node:fs/promises'
import { fileURLToPath } from 'node:url'

export const name = 'paper-reader'
export const inject = ['skills']

const SKILL_DIR = fileURLToPath(new URL('./skills/paper-reader/', import.meta.url))
const SKILL_BODY = new URL('./skills/paper-reader/SKILL.md', import.meta.url)
const PROVIDER_NAME = 'paper-reader'
const SKILL_NAME = 'paper-reader'
const DESCRIPTION =
  '可自我核对的文献精读工作台：核对解析结构保真、译文保真（数字/否定/限定保留）、' +
  '多文档比较（字段来源/可比性/冲突归因）、论文复现分级、知识单元证据回链。' +
  '当用户要求文献精读、翻译核对、多论文比较、复现验证、断言或知识图谱核对时使用。'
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
