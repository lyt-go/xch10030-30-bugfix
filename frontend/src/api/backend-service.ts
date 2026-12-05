import { request } from './client'
import { moduleMeta } from '@/data/modules'
import type { ActionResult, EntryRow, OverviewResult, PageResult } from '@/data/types'

export { moduleMeta }

export async function listEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<PageResult> {
  const query = new URLSearchParams(filters)
  query.set('size', '200')
  const items: EntryRow[] = []
  for (let page = 1; ; page++) {
    query.set('page', String(page))
    const response = await request(`/api/${key}?${query}`)
    if (!response.ok) throw new Error('业务数据读取失败')
    const result: PageResult = await response.json()
    items.push(...result.items)
    if (!result.items.length || items.length >= result.total) {
      return { ...result, items, total: items.length }
    }
  }
}

export async function createEntry(
  key: string,
  values: Record<string, string>,
): Promise<ActionResult> {
  const response = await request(`/api/${key}`, {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return await response.json()
}

export async function runAction(
  key: string,
  id: number,
  action: string,
): Promise<ActionResult> {
  const response = await request(`/api/${key}/${id}/actions`, {
    method: 'POST',
    body: JSON.stringify({ action }),
  })
  return await response.json()
}

export async function downloadEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<void> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}/export?${query}`)
  if (!response.ok) throw new Error('业务数据导出失败')
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `${key}.csv`
  document.body.appendChild(anchor)
  anchor.click()
  document.body.removeChild(anchor)
  URL.revokeObjectURL(url)
}

export async function loadOverview(): Promise<OverviewResult> {
  const response = await request('/api/overview')
  if (!response.ok) throw new Error('运营概览读取失败')
  return await response.json()
}

export type ResearchReceipt = {
  id: number
  status: string
  项目号?: string
  藏品编号?: string
  关联藏品?: string
  领用单位?: string
  领用人?: string
  领用用途?: string
  出刊材料?: string
  成果?: number | string
  归属快照?: Record<string, string>
  核验时间?: string
  消费时间?: string
  备注说明?: string
}

export async function listResearchReceipts(
  params: Record<string, string> = {},
): Promise<ResearchReceipt[]> {
  const query = new URLSearchParams(params)
  const response = await request(`/api/cross/research-receipts?${query}`)
  if (!response.ok) throw new Error('科研用途回执读取失败')
  const payload = await response.json()
  return payload.items as ResearchReceipt[]
}

export async function verifyResearchReceipt(
  receiptId: number,
  code: string,
): Promise<ActionResult> {
  const response = await request(`/api/cross/research-receipts/${receiptId}/verify`, {
    method: 'POST',
    body: JSON.stringify({ values: { 藏品编号: code } }),
  })
  return await response.json()
}

export async function reissueResearchReceipt(
  receiptId: number,
  code: string,
): Promise<ActionResult> {
  const response = await request(`/api/cross/research-receipts/${receiptId}/reissue`, {
    method: 'POST',
    body: JSON.stringify({ values: { 藏品编号: code } }),
  })
  return await response.json()
}

export async function loadPublicationCheck(
  params: Record<string, string>,
): Promise<Record<string, unknown>> {
  const query = new URLSearchParams(params)
  const response = await request(`/api/cross/publication-check?${query}`)
  if (!response.ok) throw new Error('归属对照读取失败')
  return await response.json()
}
