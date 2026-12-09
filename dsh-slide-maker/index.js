// slide-maker DSH 插件入口（ESM，免构建）。
// 职责：把随包 Skill "slide-maker" 注册到 ctx.skills（仿官方 dsh-skill-badge 的 bundled provider 模式）。
// figkit 工具在 ./tool.js 单独成行，二者解耦：即使 tools 服务不可用，Skill 仍能被发现与加载。
// 插件卸载时由框架自动清理注册，无需手写 disposer。

import { readFile } from 'node:fs/promises'
import { fileURLToPath } from 'node:url'

export const name = 'slide-maker'
export const inject = ['skills']

const SKILL_DIR = fileURLToPath(new URL('./skills/slide-maker/', import.meta.url))
const SKILL_BODY = new URL('./skills/slide-maker/SKILL.md', import.meta.url)
const PROVIDER_NAME = 'slide-maker'
const SKILL_NAME = 'slide-maker'
const DESCRIPTION =
  '可自我核对的学术演示稿工作台：核对论文转 PPT 的叙事骨架、单页信息密度、' +
  '图表公式引用的证据保留、讲解备注质量、迭代版本可比性、模板与版面一致性。' +
  '当用户要求论文转 PPT、演示稿核对、组会答辩 slides 检查时使用。'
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
