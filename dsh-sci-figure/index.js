// sci-figure DSH 插件入口（ESM，免构建）。
// 职责：把随包 Skill "sci-figure" 注册到 ctx.skills（仿官方 dsh-skill-badge 的 bundled provider 模式）。
// figkit 工具在 ./tool.js 单独成行，二者解耦：即使 tools 服务不可用，Skill 仍能被发现与加载。
// 插件卸载时由框架自动清理注册，无需手写 disposer。

import { readFile } from 'node:fs/promises'
import { fileURLToPath } from 'node:url'

export const name = 'sci-figure'
export const inject = ['skills']

const SKILL_DIR = fileURLToPath(new URL('./skills/sci-figure/', import.meta.url))
const SKILL_BODY = new URL('./skills/sci-figure/SKILL.md', import.meta.url)
const PROVIDER_NAME = 'sci-figure'
const SKILL_NAME = 'sci-figure'
const DESCRIPTION =
  '可自我核对的科研绘图工作台：从数据出符合期刊规格的图表、从截图恢复数据并重绘、多轮修改图稿，' +
  '并用 figkit 引擎对视觉规则统一、语义正确、修改边界、数据↔图稿一致、交付规格做可复跑的机器判定。' +
  '当用户要求科研绘图、图稿核对、期刊规范导出、图表取数重绘、改图边界验证时使用。'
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
