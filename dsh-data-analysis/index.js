// data-analysis DSH 插件入口（ESM，免构建）。
// 职责：把随包 Skill "data-analysis" 注册到 ctx.skills（仿官方 dsh-skill-badge 的 bundled provider 模式）。
// figkit 工具在 ./tool.js 单独成行，二者解耦：即使 tools 服务不可用，Skill 仍能被发现与加载。
// 插件卸载时由框架自动清理注册，无需手写 disposer。

import { readFile } from 'node:fs/promises'
import { fileURLToPath } from 'node:url'

export const name = 'data-analysis'
export const inject = ['skills']

const SKILL_DIR = fileURLToPath(new URL('./skills/data-analysis/', import.meta.url))
const SKILL_BODY = new URL('./skills/data-analysis/SKILL.md', import.meta.url)
const PROVIDER_NAME = 'data-analysis'
const SKILL_NAME = 'data-analysis'
const DESCRIPTION =
  '可自我核对的科研数据分析工作台：剖析数据质量并按规则清洗、按分布与设计选检验并算效应量与置信区间、' +
  '推荐并渲染发表级图表、串起导入到报告的五段流水线。' +
  '当用户要求数据清洗、统计分析、科研绘图、分析流水线、报告数字回填时使用。'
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
