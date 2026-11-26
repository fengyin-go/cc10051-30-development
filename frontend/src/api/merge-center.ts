/** 重复检测资格判定 / 合并候选组 / 领用核验的 API 封装。
 *  后端统一返回 200 + { ok, message, ... }，这里只做 JSON 解析。
 */
import { request } from './client'

export type JsonRecord = Record<string, any>

async function postJson<T = JsonRecord>(path: string, body: JsonRecord = {}): Promise<T> {
  const response = await request(path, { method: 'POST', body: JSON.stringify(body) })
  return (await response.json()) as T
}

async function getJson<T = JsonRecord>(path: string): Promise<T> {
  const response = await request(path)
  return (await response.json()) as T
}

export const mergeCenterApi = {
  state: (entityCode?: string, batch?: string) => {
    const qs = new URLSearchParams()
    if (entityCode) qs.set('entity_code', entityCode)
    if (batch) qs.set('batch', batch)
    const suffix = qs.toString() ? `?${qs.toString()}` : ''
    return getJson(`/api/merge-center/state${suffix}`)
  },
  policies: (entityCode = 'CUSTOMER') =>
    getJson(`/api/dup-detect/policy?entity_code=${encodeURIComponent(entityCode)}`),
  tighten: (body: JsonRecord) => postJson('/api/dup-detect/policy/tighten', body),
  pairs: (batch?: string) =>
    getJson(`/api/candidate-pairs${batch ? `?batch=${encodeURIComponent(batch)}` : ''}`),
  createPair: (body: JsonRecord) => postJson('/api/candidate-pairs', body),
  verifyPair: (body: JsonRecord) => postJson('/api/dup-detect/verify-pair', body),
  verifyBatch: (body: JsonRecord) => postJson('/api/dup-detect/verify-batch', body),
  submitMerge: (body: JsonRecord) => postJson('/api/dup-detect/submit-merge', body),
  precheck: (body: JsonRecord) => postJson('/api/dup-detect/selection/precheck', body),
  trace: (batchCode: string) =>
    getJson(`/api/dup-detect/trace?batch_code=${encodeURIComponent(batchCode)}`),
  groups: () => getJson('/api/merge-groups'),
  group: (idOrNo: string | number) =>
    typeof idOrNo === 'number'
      ? getJson(`/api/merge-groups/${idOrNo}`)
      : getJson(`/api/merge-groups/lookup?ref=${encodeURIComponent(idOrNo)}`),
  claim: (ref: string | number) =>
    typeof ref === 'number'
      ? postJson(`/api/merge-groups/${ref}/claim`, {})
      : postJson('/api/merge-groups/claim', { group_no: ref }),
  basis: (taskId: number | string) => getJson(`/api/golden-merge/tasks/${taskId}/basis`),
  verifyBasis: (taskId: number | string) =>
    postJson(`/api/golden-merge/tasks/${taskId}/verify`, {}),
}
