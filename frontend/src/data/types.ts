/** 工作台的记录、分页结果与操作回执。 */

export type EntryRow = {
  id: number
  status: string
  pending: boolean
  abnormal: boolean
  [field: string]: string | number | boolean
}

export type ModuleMeta = {
  key: string
  name: string
  entity: string
  desc: string
  fields: string[]
  statuses: string[]
  actions: string[]
  actionTargets: Record<string, string>
  hold?: { action: string; source: string; match_field: string; source_status: string; message: string } | null
  metrics: string[]
}

export type PageResult = {
  items: EntryRow[]
  total: number
  page: number
  size: number
}

export type ActionResult = {
  ok: boolean
  message: string
}

export type CorrectionRecord = {
  id: string
  status: string
  旧编号: string
  新编号: string
  器物身份: string
  卡片id: number
  同号卡片: { 卡片id: number; 器物身份: string; 遗物类型: string }[]
  改正前记录: Record<string, string>
  勘正事由: string
  发起人: string
  发起时间: string
  完成时间: string | null
  办结人?: string
  撤销原因?: string
}

export type HoldRecord = {
  id: string
  kind: string
  request_number: string
  reason: string
  payload: Record<string, unknown>
  status: string
  created_at: string
  resolved_at: string | null
  resolution: string | null
}

export type IntakeResult = {
  ok: boolean
  message: string
  artifact_identity: string
  artifact_number: string
  credentials: { 凭据号: string; 核验编号: string; 器物身份: string; 核验人: string; 核验时间: string }[]
  credential_count: number
}

export type OverviewResult = {
  cards: { label: string; value: number }[]
  modules: { name: string; created: number; pending: number; abnormal: number }[]
}
