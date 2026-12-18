import { del, download, get, post, saveBlob, type DownloadedFile } from './client'
import type {
  Detection,
  PageOut,
  TaskCountsOut,
  TaskDetailOut,
  TaskFeedbackOut,
  TaskFeedbackPayload,
  TaskOut
} from '@/types'

/* ------------------------------- 历史 ------------------------------- */

export interface TaskQuery {
  page?: number
  page_size?: number
  mode?: string
  status?: string
  since?: string
  until?: string
}

export function listTasks(query: TaskQuery = {}): Promise<PageOut<TaskOut>> {
  const params: Record<string, unknown> = {}
  for (const [key, value] of Object.entries(query)) {
    if (value !== undefined && value !== null && value !== '') params[key] = value
  }
  return get<PageOut<TaskOut>>('/tasks', params)
}

export function getTask(id: number): Promise<TaskDetailOut> {
  return get<TaskDetailOut>(`/tasks/${id}`)
}

export interface DetectionQuery {
  page?: number
  page_size?: number
  frame_index?: number
  class_name?: string
}

export function listTaskDetections(
  id: number,
  query: DetectionQuery = {}
): Promise<PageOut<Detection>> {
  const params: Record<string, unknown> = {}
  for (const [key, value] of Object.entries(query)) {
    if (value !== undefined && value !== null && value !== '') params[key] = value
  }
  return get<PageOut<Detection>>(`/tasks/${id}/detections`, params)
}

export function deleteTask(id: number): Promise<void> {
  return del<void>(`/tasks/${id}`)
}

export function getTaskCounts(id: number): Promise<TaskCountsOut> {
  return get<TaskCountsOut>(`/tasks/${id}/counts`)
}

export function listTaskFeedback(id: number): Promise<TaskFeedbackOut[]> {
  return get<TaskFeedbackOut[]>(`/tasks/${id}/feedback`)
}

export function createTaskFeedback(
  id: number,
  payload: TaskFeedbackPayload
): Promise<TaskFeedbackOut> {
  return post<TaskFeedbackOut>(`/tasks/${id}/feedback`, payload)
}

export const REPORT_FORMATS = ['xlsx', 'docx', 'html', 'pdf'] as const
export type ReportFormat = (typeof REPORT_FORMATS)[number]

export function reportFilename(id: number, format: ReportFormat): string {
  return `task-${String(id).padStart(6, '0')}.${format}`
}

export function fetchReport(id: number, format: ReportFormat): Promise<DownloadedFile> {
  return download(`/tasks/${id}/report`, { format }, reportFilename(id, format))
}

export async function downloadReport(id: number, format: ReportFormat): Promise<string> {
  const file = await fetchReport(id, format)
  saveBlob(file.blob, file.filename || reportFilename(id, format))
  return file.filename
}

/** 报告预览：html 直接在浏览器新窗口打开，xlsx/docx 交给下载 */

