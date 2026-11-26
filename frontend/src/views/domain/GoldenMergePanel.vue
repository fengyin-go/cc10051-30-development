<template>
  <section class="gm-panel" data-testid="golden-merge-panel">
    <div class="gm-layout">
      <!-- 可领用的合并候选组 -->
      <article class="mc-card gm-list-card">
        <header class="mc-card-head">
          <h3>可领用的合并候选组</h3>
          <button class="btn" type="button" data-testid="gm-refresh" @click="loadGroups">刷新</button>
        </header>
        <p class="mc-hint">
          候选组由重复检测的规则判定结果生成；领用请求会关联实际候选组、组成员快照与检测依据（锁定口径版本）。
        </p>
        <div class="gm-group-list" data-testid="claimable-groups">
          <div v-for="g in groups" :key="g.id" class="gm-group-item"
               :class="{ active: currentGroup && currentGroup.id === g.id }"
               :data-testid="`claimable-group-${g.id}`" :data-status="g.组状态">
            <button class="gm-group-open" type="button" :data-testid="`open-group-${g.id}`"
                    @click="openGroup(g.id)">
              <span class="gm-group-no">{{ g.组编号 }}</span>
              <span :class="['tag', statusClass(g.组状态)]">{{ g.组状态 }}</span>
              <small>{{ g.检测批次 }} ｜ {{ (g.成员记录 || []).join('、') }}</small>
              <small class="mc-muted">口径 {{ g.口径版本 }} / 阈值 {{ g.适用阈值 }}</small>
            </button>
            <button class="btn primary sm" type="button" :data-testid="`claim-button-${g.id}`"
                    :disabled="g.组状态 !== '可领用'" @click="claimGroup(g.id)">
              {{ g.task_id ? `已领用 #${g.task_id}` : '领用' }}
            </button>
          </div>
          <p v-if="!groups.length" class="mc-muted">暂无合并候选组，请先在「重复检测器」核验并合并提交。</p>
        </div>
      </article>

      <!-- 组详情：沿用已确认范围 + 处理前核验 -->
      <article class="mc-card gm-detail-card" data-testid="group-detail">
        <template v-if="currentGroup">
          <header class="mc-card-head">
            <h3 data-testid="detail-title">{{ currentGroup.组编号 }}</h3>
            <span :class="['tag', statusClass(currentGroup.组状态)]">{{ currentGroup.组状态 }}</span>
          </header>

          <div class="gm-block" data-testid="confirmed-scope">
            <h4>已确认范围（打开组时沿用提交时确认的成员与候选对）</h4>
            <div class="gm-members">
              <label v-for="(m, i) in currentGroup.成员记录" :key="m" class="gm-member"
                     :data-testid="`scope-member-${m}`">
                <input type="checkbox" checked disabled data-scope="confirmed" />
                <strong>{{ m }}</strong>
                <span class="mc-muted">{{ currentGroup.成员名称?.[i] }}</span>
              </label>
            </div>
            <div class="mc-muted">
              已确认候选对：<span data-testid="confirmed-pair-nos">{{ (currentGroup.确认候选对 || []).join('、') }}</span>
            </div>
            <div v-if="(currentGroup.关联记录 || []).length" class="gm-related" data-testid="related-records">
              关联但未纳入确认范围：{{ currentGroup.关联记录.join('、') }}
              （未通过邻边 {{ (currentGroup.未通过候选对 || []).join('、') }}
              低于阈值，不能因邻边通过而被当成已确认合并）
            </div>
          </div>

          <div class="gm-block basis" data-testid="basis-panel">
            <h4>检测依据与判定口径</h4>
            <dl>
              <div><dt>检测批次</dt><dd data-testid="basis-batch">{{ currentGroup.检测批次 }}</dd></div>
              <div><dt>口径版本</dt><dd data-testid="basis-version">{{ currentGroup.口径版本 }}</dd></div>
              <div><dt>适用阈值</dt><dd data-testid="basis-threshold">{{ currentGroup.适用阈值 }}</dd></div>
              <div><dt>阈值口径</dt><dd>{{ currentGroup.阈值口径 }}</dd></div>
              <div><dt>判定依据</dt><dd data-testid="basis-detail">{{ currentGroup.判定依据 }}</dd></div>
            </dl>
            <p v-if="basis && basis.current_version && basis.rule_still_current === false"
               class="gm-version-note" data-testid="version-divergence">
              注意：该组锁定口径 {{ basis.pinned_version }}，当前最新口径为 {{ basis.current_version }}；
              两个口径同时保留，继续处理原候选组仍按锁定的 {{ basis.pinned_version }} 判定，
              下一次新检测才使用 {{ basis.current_version }}。
            </p>
          </div>

          <div class="gm-actions">
            <button class="btn" type="button" data-testid="verify-basis"
                    :disabled="busy || !taskId" @click="verifyBasis">
              核验组成员及判定口径
            </button>
            <button v-if="!taskId" class="btn primary" type="button"
                    data-testid="claim-in-detail" @click="claimGroup(currentGroup.id)">
              领用该候选组以取得合并任务
            </button>
            <button v-else class="btn primary" type="button" data-testid="execute-merge"
                    :disabled="busy || task?.status === '已合并'" @click="executeMerge">
              执行合并（任务 #{{ taskId }} {{ task?.status }}）
            </button>
          </div>

          <p v-if="message" class="mc-ok" data-testid="gm-message">{{ message }}</p>
          <p v-if="errorMessage" class="error-text" data-testid="gm-error">{{ errorMessage }}</p>
          <p v-if="mergeResult" class="mc-ok" data-testid="merge-result">
            合并结果（金记录标识）：<strong>{{ mergeResult }}</strong>
          </p>

          <div v-if="basis" class="gm-verification" data-testid="basis-verification"
               :data-consistent="String(basis.consistent)">
            <h4>处理前核验结果：
              <span :class="basis.consistent ? 'mc-ok' : 'error-text'" data-testid="basis-consistent">
                {{ basis.consistent ? '一致，可继续办理' : '不一致，应重查' }}
              </span>
              <span v-if="basis.consistent" class="tag tag-ok" data-testid="actually-mergeable">
                实际可合并：是（按锁定口径 {{ basis.pinned_version }} 判定）
              </span>
              <span v-else class="tag tag-bad" data-testid="actually-mergeable">实际可合并：否，应重查</span>
            </h4>
            <ul>
              <li v-for="(c, i) in basis.checks" :key="i" :data-testid="`basis-check-${i}`"
                  :data-ok="String(c.ok)">
                {{ c.ok ? '✅' : '⚠️' }} <strong>{{ c.name }}</strong> —— {{ c.detail }}
              </li>
            </ul>
            <ul v-if="basis.confirmed_pairs?.length" class="gm-pair-basis">
              <li v-for="d in basis.confirmed_pairs" :key="d.候选对编号">
                {{ d.候选对编号 }}：相似度 {{ d.相似度 }}，锁定口径 {{ d.口径版本 }}
                阈值 {{ d.适用阈值 }} → {{ d.still_eligible ? '仍达标，可合并' : '已不达标，应重查' }}
              </li>
            </ul>
          </div>
        </template>

        <div v-else class="gm-placeholder" data-testid="no-group-selected">
          <p>从左侧选择一个合并候选组，或在重复检测器页点击「在金记录合并页打开组」。</p>
        </div>
      </article>
    </div>
  </section>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'

import { runAction } from '@/api/backend-service'
import { mergeCenterApi, type JsonRecord } from '@/api/merge-center'

const route = useRoute()

const groups = ref<JsonRecord[]>([])
const currentGroup = ref<JsonRecord | null>(null)
const basis = ref<JsonRecord | null>(null)
const task = ref<JsonRecord | null>(null)
const taskId = ref<number | null>(null)
const busy = ref(false)
const message = ref('')
const errorMessage = ref('')
const mergeResult = ref('')

function statusClass(status: string): string {
  if (status === '可领用') return 'tag-ok'
  if (status === '已领用' || status === '待合并') return 'tag-current'
  if (status === '已合并') return 'tag-history'
  return 'tag-wait'
}

async function loadGroups() {
  const data = await mergeCenterApi.groups()
  groups.value = data.items || []
}

async function openGroup(refValue: string | number) {
  errorMessage.value = ''
  message.value = ''
  mergeResult.value = ''
  basis.value = null
  task.value = null
  taskId.value = null
  const data = await mergeCenterApi.group(refValue)
  if (!data.ok) {
    errorMessage.value = data.message || '候选组不存在'
    return
  }
  currentGroup.value = data.group
  if (data.group.task_id) {
    await openTask(Number(data.group.task_id))
  }
}

async function openTask(id: number) {
  const data = await mergeCenterApi.basis(id)
  taskId.value = id
  if (data.task) task.value = data.task
  if (data.group) currentGroup.value = data.group
  basis.value = data.ok ? data : null
  if (task.value?.合并结果) mergeResult.value = String(task.value.合并结果)
}

async function claimGroup(id: number | string) {
  busy.value = true
  errorMessage.value = ''
  try {
    const data = await mergeCenterApi.claim(id)
    if (!data.ok) throw new Error(data.message)
    message.value = data.message
    await loadGroups()
    if (data.task_id) await openTask(Number(data.task_id))
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '领用失败'
  } finally {
    busy.value = false
  }
}

async function verifyBasis() {
  if (!taskId.value) return
  busy.value = true
  errorMessage.value = ''
  try {
    const data = await mergeCenterApi.verifyBasis(taskId.value)
    basis.value = data
    if (!data.ok) {
      errorMessage.value = data.message
    } else {
      message.value = data.message
    }
    if (data.task) task.value = data.task
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '口径核验失败'
  } finally {
    busy.value = false
  }
}

async function executeMerge() {
  if (!taskId.value) return
  busy.value = true
  errorMessage.value = ''
  try {
    const result = await runAction('golden_merge', taskId.value, '执行合并')
    if (!result.ok) throw new Error(result.message)
    message.value = result.message
    if (result.entry) {
      task.value = result.entry as JsonRecord
      mergeResult.value = String(result.entry.合并结果 || '')
    }
    await Promise.all([loadGroups(), openTask(taskId.value)])
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '执行合并失败'
  } finally {
    busy.value = false
  }
}

onMounted(async () => {
  await loadGroups()
  const qTask = route.query.task
  const qGroup = route.query.group
  if (qTask) {
    await openTask(Number(qTask))
  } else if (qGroup) {
    await openGroup(String(qGroup))
  }
})
</script>

<style scoped>
.gm-panel { margin: 12px 0; }
.gm-layout { display: grid; grid-template-columns: 360px 1fr; gap: 12px; align-items: start; }
.mc-card { background: #fff; border: 1px solid var(--border); border-radius: 10px; padding: 14px 16px; }
.mc-card-head { display: flex; justify-content: space-between; align-items: center; gap: 10px; }
.mc-card-head h3 { margin: 0; font-size: 15px; }
.mc-hint { font-size: 12.5px; color: var(--muted); line-height: 1.7; margin: 8px 0; }
.mc-muted { color: var(--muted); font-size: 12px; }
.mc-ok { color: #15803d; font-size: 13px; }
.error-text { color: #b42318; font-size: 13px; }
.tag { display: inline-block; padding: 1px 8px; border-radius: 999px; font-size: 12px; border: 1px solid transparent; white-space: nowrap; }
.tag-ok { background: #dcfce7; color: #15803d; border-color: #86efac; }
.tag-bad { background: #fee2e2; color: #b42318; border-color: #fca5a5; }
.tag-wait { background: #f1f5f9; color: #475569; border-color: #cbd5e1; }
.tag-current { background: #dbeafe; color: #1d4ed8; border-color: #93c5fd; }
.tag-history { background: #f5f5f4; color: #78716c; border-color: #d6d3d1; }
.gm-group-list { display: flex; flex-direction: column; gap: 8px; margin-top: 10px; max-height: 70vh; overflow-y: auto; }
.gm-group-item { display: flex; gap: 8px; align-items: center; border: 1px solid var(--border); border-radius: 8px; padding: 8px 10px; }
.gm-group-item.active { border-color: var(--brand); box-shadow: 0 0 0 1px var(--brand) inset; }
.gm-group-open { border: none; background: none; text-align: left; cursor: pointer; display: flex; flex-direction: column; gap: 3px; flex: 1; padding: 0; font-size: 13px; }
.gm-group-no { font-weight: 700; }
.btn.sm { padding: 4px 10px; font-size: 12.5px; white-space: nowrap; }
.gm-detail-card { min-height: 420px; }
.gm-block { margin-top: 14px; }
.gm-block h4 { margin: 0 0 8px; font-size: 13.5px; }
.gm-members { display: flex; flex-wrap: wrap; gap: 10px; margin-bottom: 8px; }
.gm-member { display: inline-flex; align-items: center; gap: 6px; border: 1px solid #86efac; background: #f0fdf4; border-radius: 999px; padding: 4px 12px; font-size: 13px; }
.gm-related { margin-top: 8px; font-size: 12.5px; color: #b42318; background: #fef2f2; border-radius: 6px; padding: 8px 10px; }
.basis dl { margin: 0; display: grid; grid-template-columns: 1fr; gap: 4px; }
.basis dl > div { display: grid; grid-template-columns: 80px 1fr; gap: 8px; font-size: 13px; }
.basis dt { color: var(--muted); }
.basis dd { margin: 0; }
.gm-version-note { margin-top: 8px; background: #fffbeb; border: 1px solid #fcd34d; border-radius: 6px; padding: 8px 10px; font-size: 12.5px; }
.gm-actions { display: flex; gap: 10px; margin: 16px 0 8px; flex-wrap: wrap; }
.gm-verification { border-top: 1px dashed var(--border); margin-top: 12px; padding-top: 10px; }
.gm-verification ul { font-size: 12.5px; line-height: 1.8; padding-left: 18px; }
.gm-pair-basis { color: #334155; }
.gm-placeholder { display: grid; place-items: center; min-height: 300px; color: var(--muted); font-size: 13px; }
@media (max-width: 1100px) { .gm-layout { grid-template-columns: 1fr; } }
</style>
