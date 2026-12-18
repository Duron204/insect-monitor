import { get } from './client'

/** 一条审计记录（后端 /api/audit/logs 原样返回）。 */
export interface AuditLogRow {
  id: number
  ts: string
  actor_id?: number | null
  actor_name?: string | null
  action: string
  target?: string | null
  detail?: string | null
  prev_hash?: string | null
  entry_hash: string
}

export interface AuditVerifyOut {
  ok: boolean
  count: number
  broken_at?: number | null
  head_hash?: string | null
  first_ts?: string | null
  last_ts?: string | null
}

export function listAuditLogs(limit = 50, offset = 0): Promise<{ items: AuditLogRow[]; limit: number; offset: number }> {
  return get('/audit/logs', { limit, offset })
}

export function verifyAudit(): Promise<AuditVerifyOut> {
  return get('/audit/verify')
}
