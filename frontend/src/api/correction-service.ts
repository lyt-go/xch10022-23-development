/** 重编号勘正、搁置申请与入库核验接口封装。 */
import { request } from './client'
import type { CorrectionRecord, HoldRecord, IntakeResult } from '@/data/types'

/** 统一返回结构：ok 表示 HTTP 是否成功；409（冲突/搁置）时把后端 detail 透出。 */
export type ApiOutcome<T> =
  | { ok: true; status: number; body: T }
  | { ok: false; status: number; message: string }

async function send<T>(path: string, init?: RequestInit): Promise<ApiOutcome<T>> {
  const response = await request(path, init)
  const text = await response.text()
  const body = text ? (JSON.parse(text) as T & { detail?: string }) : ({} as T)
  if (response.ok) return { ok: true, status: response.status, body: body as T }
  const message =
    (body as { detail?: string }).detail ?? `接口返回 ${response.status}，操作未完成`
  return { ok: false, status: response.status, message }
}

export function listCorrections(): Promise<ApiOutcome<{ items: CorrectionRecord[]; total: number }>> {
  return send('/api/artifact_register/corrections')
}

export function openCorrection(payload: {
  old_number: string
  artifact_identity: string
  new_number: string
  reason?: string
}): Promise<ApiOutcome<{ ok: boolean; message: string; correction: CorrectionRecord }>> {
  return send('/api/artifact_register/corrections', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export function completeCorrection(
  correctionId: string,
): Promise<ApiOutcome<{ ok: boolean; message: string; correction: CorrectionRecord }>> {
  return send(`/api/artifact_register/corrections/${correctionId}/complete`, { method: 'POST' })
}

export function cancelCorrection(
  correctionId: string,
): Promise<ApiOutcome<{ ok: boolean; message: string; correction: CorrectionRecord }>> {
  return send(`/api/artifact_register/corrections/${correctionId}/cancel`, { method: 'POST' })
}

export function correctionHistory(
  entryId: number,
): Promise<
  ApiOutcome<{
    artifact_identity: string
    current_number: string
    card_history: Record<string, string>[]
    corrections: CorrectionRecord[]
  }>
> {
  return send(`/api/artifact_register/${entryId}/correction-history`)
}

export function listHolds(): Promise<ApiOutcome<{ items: HoldRecord[]; total: number }>> {
  return send('/api/artifact_register/holds')
}

export function retryHold(
  holdId: string,
): Promise<ApiOutcome<{ ok: boolean; message: string; hold: HoldRecord }>> {
  return send(`/api/artifact_register/holds/${holdId}/retry`, { method: 'POST' })
}

export function verifyIntake(payload: {
  artifact_number?: string
  artifact_identity?: string
  operator?: string
}): Promise<ApiOutcome<IntakeResult>> {
  return send('/api/artifact_register/intake-verifications', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}
