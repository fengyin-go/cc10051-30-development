<template>
  <section class="mc-panel" data-testid="dup-detect-panel">
    <!-- 口径版本：阈值区分实体与来源组合，调整只影响下一次新检测 -->
    <article class="mc-card">
      <header class="mc-card-head">
        <h3>判定口径与阈值版本</h3>
        <div class="mc-inline">
          <label class="mc-mini-label">实体编码
            <input v-model="entityCode" data-testid="policy-entity-input" class="mc-input" />
          </label>
          <button class="btn" type="button" data-testid="refresh-policy" @click="loadPolicies">刷新口径</button>
          <span class="tag tag-current" data-testid="current-policy-version">
            当前口径：{{ currentVersion || '未配置' }}
          </span>
        </div>
      </header>
      <p class="mc-hint">
        阈值口径按「实体 + 来源组合」解析：来源组合专属阈值优先，其次实体默认（*）。
        同一候选对调换 A/B 顺序，pair_key、来源组合与判定结论不变。
        同一金记录的候选组必须用同一版规则检查：口径调整会发布新版本快照，
        已领用的候选组继续永久锁定原版本，新旧两个不同口径同时存在、同时可查。
      </p>

      <table class="data-table mc-table" data-testid="policy-table">
        <thead>
          <tr><th>版本</th><th>状态</th><th>阈值口径（实体 × 来源组合 = 阈值）</th><th>变更说明 / 时间</th></tr>
        </thead>
        <tbody>
          <tr v-for="v in policies" :key="v.id" :data-testid="`policy-row-${v.id}`">
            <td><strong>{{ v.版本号 }}</strong></td>
            <td>
              <span :class="['tag', v.口径状态 === '当前版本' ? 'tag-current' : 'tag-history']">
                {{ v.口径状态 }}
              </span>
            </td>
            <td>
              <div v-for="(t, i) in v.thresholds" :key="i" class="threshold-line"
                   :data-testid="`threshold-${v.版本号}-${i}`">
                {{ t.实体编码 }} × {{ t.来源组合 }}
                <span class="mc-muted">（{{ t.来源组合名称 || '来源组合口径' }}）</span>
                = <strong>{{ Number(t.阈值).toFixed(2) }}</strong>
              </div>
            </td>
            <td class="mc-muted">{{ v.变更说明 }}<br /><small>{{ v.发布时间 }}</small></td>
          </tr>
        </tbody>
      </table>

      <form class="mc-form" data-testid="tighten-form" @submit.prevent="tightenRule">
        <label class="mc-mini-label">新阈值
          <input v-model="newThreshold" data-testid="threshold-input" class="mc-input mc-w120"
                 placeholder="如 0.97" inputmode="decimal" />
        </label>
        <label class="mc-mini-label">来源组合（留空 * 为实体默认）
          <input v-model="comboInput" data-testid="combo-input" class="mc-input mc-w200"
                 placeholder="SRC_CRM|SRC_MALL" />
        </label>
        <button class="btn primary" type="button" data-testid="tighten-rule"
                :disabled="busy" @click="tightenRule">
          收紧阈值并发布新口径
        </button>
        <span v-if="policyMessage" class="mc-ok" data-testid="policy-message">{{ policyMessage }}</span>
        <small class="mc-hint" data-testid="version-coexist-hint">
          发布后旧版与新版两个不同口径同时存在：已领用的原候选组沿用旧版（如 v1=0.90），
          下一次新检测自动使用新版（如 v2=0.97）。
        </small>
      </form>
    </article>

    <!-- 检测批次选择 / 检测列表入口 -->
    <article class="mc-card">
      <header class="mc-card-head">
        <h3>检测批次与候选对</h3>
        <div class="mc-inline">
          <select v-model="batchCode" class="mc-input" data-testid="batch-select" @change="onBatchChange">
            <option v-for="b in batches" :key="b.id" :value="b.检测批次">
              #{{ b.id }} {{ b.检测批次 }}（{{ b.实体编码 }} / {{ b.status }}）
            </option>
          </select>
          <button class="btn" type="button" data-testid="verify-all" :disabled="busy" @click="verifyAll">
            全部规则核验
          </button>
          <button class="btn" type="button" data-testid="precheck-selection"
                  :disabled="busy" @click="precheckSelection">
            提交前核对（可续办 / 应重查）
          </button>
          <button class="btn primary" type="button" data-testid="submit-merge"
                  :disabled="busy" @click="submitMerge">
            合并提交
            <span v-if="selectedIds.length" class="mc-count-badge" data-testid="submit-count">
              {{ selectedIds.length }}
            </span>
          </button>
          <button class="btn ghost" type="button" data-testid="toggle-add-pair" @click="showAddPair = !showAddPair">
            登记候选对
          </button>
        </div>
      </header>

      <div v-if="showAddPair" class="mc-form" data-testid="new-pair-form">
        <label>记录A<input v-model="pairForm.a" data-testid="new-pair-a" class="mc-input" placeholder="C3001" /></label>
        <label>记录B<input v-model="pairForm.b" data-testid="new-pair-b" class="mc-input" placeholder="C3002" /></label>
        <label>来源A<input v-model="pairForm.srcA" data-testid="new-pair-source-a" class="mc-input" placeholder="SRC_CRM" /></label>
        <label>来源B<input v-model="pairForm.srcB" data-testid="new-pair-source-b" class="mc-input" placeholder="SRC_MALL" /></label>
        <label>相似度<input v-model="pairForm.score" data-testid="new-pair-score" class="mc-input mc-w100" placeholder="0.94" /></label>
        <button class="btn primary" type="button" data-testid="add-pair" @click="addPair">加入检测候选</button>
        <span class="mc-hint">A/B 任意顺序提交都会规范化为同一候选对，重复提交不多建。</span>
      </div>

      <div v-if="precheck" class="mc-banner" :class="precheck.continuable ? 'banner-ok' : 'banner-warn'"
           data-testid="precheck-banner">
        <strong data-testid="precheck-result"
                :data-result-state="precheck.continuable ? 'continuable' : 'recheck_required'">
          提交前核对结果：<span data-testid="precheck-result-text">{{ precheck.result }}</span>
        </strong>
        <span>{{ precheck.message }}</span>
        <ul class="mc-reason-list" data-testid="precheck-items">
          <li v-for="(item, i) in precheck.items" :key="i"
              :data-testid="`precheck-item-${item.status}`">
            <span :class="['tag', item.status === 'continuable' ? 'tag-ok' : 'tag-bad']">{{ item.result }}</span>
            {{ item.reason }}
          </li>
        </ul>
        <small class="mc-muted">原选中关系已保留在下方勾选状态中，可直接续办或按原因重查/改选。</small>
      </div>

      <p v-if="notice" class="mc-ok" data-testid="action-message">{{ notice }}</p>
      <p v-if="errorMessage" class="error-text" data-testid="error-message">{{ errorMessage }}</p>
      <p v-if="submitResult && !submitResult.ok" class="error-text" data-testid="submit-reject-message">
        {{ submitResult.message }}
      </p>

      <div class="mc-table-scroll">
        <table class="data-table mc-table" data-testid="pair-table">
          <thead>
            <tr>
              <th>选择</th><th>候选对 / 关系</th><th>来源组合</th><th>相似度</th>
              <th>适用口径</th><th>核验状态</th><th>判定结论与拒收/被拒原因（接受与拒绝均按原数据回查）</th><th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="p in pairs" :key="p.id" :data-testid="`pair-row-${p.id}`"
                :data-status="p.核验状态" :data-eligible="String(p.是否可合并)">
              <td>
                <input type="checkbox" :checked="!!checked[p.id]"
                       :data-testid="`pair-check-${p.id}`"
                       @change="toggleCheck(p)" />
              </td>
              <td>
                <strong>{{ p.候选对编号 }}</strong><br />
                <span data-testid="pair-key">{{ p.pair_key }}</span><br />
                <small class="mc-muted">{{ p.记录A名称 || p.记录A }} ↔ {{ p.记录B名称 || p.记录B }}</small>
              </td>
              <td>
                {{ p.来源组合 }}
                <br /><small class="mc-muted">{{ p.来源组合名称 }}</small>
              </td>
              <td><strong :data-testid="`pair-score-${p.id}`">{{ Number(p.相似度).toFixed(2) }}</strong></td>
              <td data-testid="pair-basis">
                <template v-if="p.口径版本">
                  {{ p.口径版本 }} / 阈值 {{ p.适用阈值 }}
                  <br /><small class="mc-muted">{{ p.阈值口径 }}</small>
                </template>
                <span v-else class="mc-muted">未核验</span>
              </td>
              <td>
                <span :class="['tag', statusTagClass(p.核验状态)]" :data-testid="`pair-status-${p.id}`">
                  {{ p.核验状态 }}
                </span>
              </td>
              <td class="mc-reason" :data-testid="`reject-reason-${p.id}`">
                {{ p.判定原因 || '尚未执行规则核验' }}
                <div v-if="symmetry[p.id]" class="mc-sym" :data-testid="`symmetry-${p.id}`">
                  互换顺序复核：{{ symmetry[p.id] }}
                </div>
              </td>
              <td class="mc-row-actions">
                <button class="link" type="button" :data-testid="`verify-pair-${p.id}`"
                        @click="verifyOne(p)">规则核验</button>
                <button class="link" type="button" :data-testid="`symmetry-verify-${p.id}`"
                        @click="symmetryVerify(p)">调换顺序核验</button>
              </td>
            </tr>
            <tr v-if="!pairs.length">
              <td colspan="8" class="empty-state">该批次暂无候选对，可通过「登记候选对」构造 0.94 客户候选</td>
            </tr>
          </tbody>
        </table>
      </div>
    </article>

    <!-- 按判定结果生成的可领用合并候选组 -->
    <article class="mc-card">
      <header class="mc-card-head">
        <h3>按判定结果生成的合并候选组</h3>
        <button class="btn" type="button" data-testid="refresh-groups" @click="loadGroups">刷新候选组</button>
      </header>
      <p class="mc-hint">
        只有同一版口径下规则核验通过的边才会确认成组；低于阈值的关系不能因为邻边通过
        就被直接当成已确认合并——未达标邻边的对端仅列为关联记录，不会被连带合并。
        重复检测输出不会多建合并候选组：同一批次/口径/成员重复提交幂等返回同一组。
      </p>
      <div class="mc-group-grid" data-testid="group-list">
        <div v-for="g in groups" :key="g.id" class="mc-group-card"
             :data-testid="`candidate-group-${g.id}`" :data-status="g.组状态">
          <div class="mc-group-title">
            <strong>{{ g.组编号 }}</strong>
            <span :class="['tag', g.组状态 === '可领用' ? 'tag-ok' : g.组状态 === '已领用' ? 'tag-current' : 'tag-history']">
              {{ g.组状态 }}
            </span>
          </div>
          <div>批次：{{ g.检测批次 }} ｜ 实体：{{ g.实体编码 }}</div>
          <div>已确认范围：
            <strong :data-testid="`group-members-${g.id}`">{{ (g.成员记录 || []).join('、') }}</strong>
          </div>
          <div v-if="(g.关联记录 || []).length" class="error-text">
            关联但未确认（弱边不连坐）：{{ g.关联记录.join('、') }}
            ｜ 未通过对：{{ (g.未通过候选对 || []).join('、') }}
          </div>
          <div class="mc-muted">
            锁定口径 {{ g.口径版本 }} / 阈值 {{ g.适用阈值 }} ｜ {{ g.阈值口径 }}
          </div>
          <div class="mc-group-actions">
            <button class="btn primary" type="button" :data-testid="`claim-${g.id}`"
                    :disabled="g.组状态 !== '可领用'" @click="claim(g)">
              {{ g.task_id ? `已领用（任务 #${g.task_id}）` : '领用' }}
            </button>
            <button class="btn" type="button" :data-testid="`goto-merge-${g.id}`" @click="gotoMerge(g)">
              在金记录合并页打开组
            </button>
            <span v-if="claimMessages[g.id]" class="mc-ok" :data-testid="`claim-message-${g.id}`">
              {{ claimMessages[g.id] }}
            </span>
          </div>
        </div>
        <p v-if="!groups.length" class="mc-muted" data-testid="no-groups">
          尚未生成合并候选组：勾选核验通过的候选对并点击「合并提交」。
        </p>
      </div>
    </article>

    <!-- 批次回查：接受与拒收理由 + 审计轨迹 -->
    <article class="mc-card">
      <header class="mc-card-head">
        <h3>检测批次回查（接受 / 拒收理由按原数据可查）</h3>
        <div class="mc-inline">
          <button class="btn" type="button" data-testid="trace-batch" @click="loadTrace(batchCode)">
            回查当前批次
          </button>
        </div>
      </header>

      <div class="mc-batch-list" data-testid="batch-list">
        <span v-for="b in batches" :key="b.id" class="mc-batch-chip" :data-testid="`batch-chip-${b.id}`">
          {{ b.检测批次 }}
          <button class="link" type="button" :data-testid="`check-reject-${b.id}`"
                  @click="checkBatch(b)">核对拒收理由</button>
        </span>
      </div>

      <div v-if="trace" class="mc-trace" data-testid="batch-trace">
        <h4>
          {{ trace.batch.检测批次 }} 回查摘要：
          <span data-testid="trace-summary">{{ JSON.stringify(trace.summary) }}</span>
        </h4>
        <div class="mc-trace-cols">
          <div>
            <h5 class="mc-ok">实际接受（{{ trace.accepted_pairs.length }}）</h5>
            <ul data-testid="trace-accepted">
              <li v-for="p in trace.accepted_pairs" :key="p.id">
                {{ p.候选对编号 }}（{{ p.pair_key }}，{{ Number(p.相似度).toFixed(2) }}）：{{ p.判定原因 }}
              </li>
            </ul>
            <h5 class="error-text">未取得资格 / 拒收（{{ trace.rejected_pairs.length }}）</h5>
            <ul data-testid="trace-rejected">
              <li v-for="p in trace.rejected_pairs" :key="p.id" :data-testid="`trace-reject-${p.id}`">
                {{ p.候选对编号 }}（{{ p.pair_key }}，{{ Number(p.相似度).toFixed(2) }}）：
                <span data-testid="trace-reject-reason">{{ p.判定原因 }}</span>
              </li>
            </ul>
          </div>
          <div>
            <h5>候选组与合并任务</h5>
            <ul data-testid="trace-groups">
              <li v-for="g in trace.groups" :key="g.id">
                {{ g.组编号 }} / {{ g.组状态 }} / 口径 {{ g.口径版本 }} /
                成员 {{ (g.成员记录 || []).join('、') }}
              </li>
            </ul>
            <h5>处理轨迹</h5>
            <ul class="mc-audit" data-testid="trace-audits">
              <li v-for="a in trace.audits" :key="a.id">
                <small class="mc-muted">{{ a.时间 }}</small>
                【{{ a.动作 }}｜{{ a.结论 }}】{{ a.对象编号 }} —— {{ a.说明 }}
              </li>
            </ul>
          </div>
        </div>
      </div>
    </article>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { listEntries } from '@/api/backend-service'
import { mergeCenterApi, type JsonRecord } from '@/api/merge-center'

const route = useRoute()
const router = useRouter()

const entityCode = ref('CUSTOMER')
const batchCode = ref('DUP-CUST-094')
const batches = ref<JsonRecord[]>([])
const policies = ref<JsonRecord[]>([])
const currentVersion = ref('')
const pairs = ref<JsonRecord[]>([])
const groups = ref<JsonRecord[]>([])
const checked = reactive<Record<number, boolean>>({})
const snapshots = reactive<Record<number, JsonRecord>>({})
const symmetry = reactive<Record<number, string>>({})
const claimMessages = reactive<Record<number, string>>({})

const busy = ref(false)
const notice = ref('')
const errorMessage = ref('')
const policyMessage = ref('')
const newThreshold = ref('0.97')
const comboInput = ref('')
const showAddPair = ref(false)
const pairForm = reactive({ a: '', b: '', srcA: 'SRC_CRM', srcB: 'SRC_MALL', score: '0.94' })
const precheck = ref<JsonRecord | null>(null)
const submitResult = ref<JsonRecord | null>(null)
const trace = ref<JsonRecord | null>(null)
const pinVersion = ref('')

const selectedIds = computed(() =>
  Object.entries(checked).filter(([, v]) => v).map(([k]) => Number(k)),
)

// 没有显式勾选时，对整批候选做核对/提交（服务端仍会逐对校验并分隔被拒关系）。
const effectiveIds = computed(() =>
  selectedIds.value.length ? selectedIds.value : pairs.value.map((p) => Number(p.id)),
)

function snapshotPair(p: JsonRecord) {
  snapshots[Number(p.id)] = {
    相似度: p.相似度,
    口径版本: pinVersion.value || p.口径版本 || undefined,
  }
}

function statusTagClass(status: string): string {
  if (status === '可合并') return 'tag-ok'
  if (status === '已拒绝') return 'tag-bad'
  return 'tag-wait'
}

async function loadBatches() {
  try {
    const page = await listEntries('dup_detect', { size: '200' } as Record<string, string>)
    batches.value = page.items
    if (!batches.value.some((b) => b.检测批次 === batchCode.value) && batches.value[0]) {
      batchCode.value = String(batches.value[0].检测批次)
    }
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '检测列表读取失败'
  }
}

async function loadPolicies() {
  const data = await mergeCenterApi.policies(entityCode.value)
  policies.value = data.versions || []
  currentVersion.value = data.current_version || ''
}

async function loadPairs() {
  const data = await mergeCenterApi.pairs(batchCode.value)
  pairs.value = data.items || []
}

async function loadGroups() {
  const data = await mergeCenterApi.groups()
  groups.value = data.items || []
}

async function refreshAll() {
  errorMessage.value = ''
  notice.value = ''
  precheck.value = null
  submitResult.value = null
  await Promise.all([loadPairs(), loadGroups()])
}

async function onBatchChange() {
  // 判定入口按实体区分：切换批次时把实体口径同步为该批次登记的实体。
  const batch = batches.value.find((b) => b.检测批次 === batchCode.value)
  if (batch?.实体编码) entityCode.value = String(batch.实体编码)
  await Promise.all([loadPolicies(), refreshAll()])
}

function toggleCheck(p: JsonRecord) {
  const id = Number(p.id)
  checked[id] = !checked[id]
  if (checked[id]) {
    // 记录选中瞬间的检测结果快照，供提交前判断“检测结果是否变化”。
    snapshots[id] = { 相似度: p.相似度, 口径版本: pinVersion.value || p.口径版本 || undefined }
  }
}

async function verifyOne(p: JsonRecord) {
  busy.value = true
  errorMessage.value = ''
  try {
    const data = await mergeCenterApi.verifyPair({ pair_id: p.id })
    if (!data.ok) throw new Error(data.message)
    Object.assign(p, data.pair)
    // 核验通过即纳入拟提交选择；拒绝的关系不自动勾选（已勾选的保留，由提交服务端拦截）。
    if (data.eligible) {
      checked[Number(p.id)] = true
      snapshotPair(data.pair)
    }
    notice.value = data.pair.判定原因
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '规则核验失败'
  } finally {
    busy.value = false
  }
}

async function symmetryVerify(p: JsonRecord) {
  // 故意交换 A/B 与来源顺序：服务端规范化后必须得到同一个 pair_key 与结论。
  const data = await mergeCenterApi.verifyPair({
    检测批次: p.检测批次,
    实体编码: p.实体编码,
    记录A: p.记录B,
    记录B: p.记录A,
    来源A: p.来源B,
    来源B: p.来源A,
    相似度: p.相似度,
  })
  if (data.ok) {
    const sameKey = data.pair.pair_key === p.pair_key
    const sameVerdict = data.eligible === p.是否可合并 || !p.口径版本
    symmetry[p.id] = sameKey && sameVerdict
      ? `调换后 pair_key=${data.pair.pair_key}，结论「${data.pair.判定结论}」与原顺序一致。`
      : `调换后结论变化，请检查！(${data.pair.pair_key})`
    Object.assign(p, data.pair)
  } else {
    symmetry[p.id] = data.message || '核验失败'
  }
}

async function verifyAll() {
  busy.value = true
  errorMessage.value = ''
  try {
    const data = await mergeCenterApi.verifyBatch({ batch_code: batchCode.value })
    if (!data.ok) throw new Error(data.message)
    notice.value = data.message
    await loadPairs()
    // 按判定结果生成默认选择：所有可合并候选自动勾选，便于直接合并提交。
    for (const p of pairs.value) {
      if (p.是否可合并) {
        checked[Number(p.id)] = true
        snapshotPair(p)
      }
    }
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '批量核验失败'
  } finally {
    busy.value = false
  }
}

function selectionPayload(): JsonRecord[] {
  return effectiveIds.value.map((id) => {
    const p = pairs.value.find((x) => Number(x.id) === id)
    return {
      pair_id: id,
      相似度: snapshots[id]?.相似度 ?? p?.相似度,
      口径版本: snapshots[id]?.口径版本 || pinVersion.value || undefined,
    }
  })
}

async function precheckSelection() {
  busy.value = true
  errorMessage.value = ''
  try {
    const data = await mergeCenterApi.precheck({
      batch_code: batchCode.value,
      selections: selectionPayload(),
    })
    precheck.value = data
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '提交前核对失败'
  } finally {
    busy.value = false
  }
}

async function submitMerge() {
  busy.value = true
  errorMessage.value = ''
  submitResult.value = null
  try {
    const data = await mergeCenterApi.submitMerge({
      batch_code: batchCode.value,
      pair_ids: effectiveIds.value,
    })
    submitResult.value = data
    if (!data.ok) {
      errorMessage.value = data.message
    } else {
      notice.value = data.message
    }
    await Promise.all([loadPairs(), loadGroups()])
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '合并提交失败'
  } finally {
    busy.value = false
  }
}

async function tightenRule() {
  const threshold = Number(newThreshold.value)
  if (!Number.isFinite(threshold)) {
    policyMessage.value = '请输入合法阈值'
    return
  }
  busy.value = true
  policyMessage.value = ''
  try {
    const body: JsonRecord = { entity_code: entityCode.value, threshold }
    if (comboInput.value.trim()) body.source_combo = comboInput.value.trim()
    const data = await mergeCenterApi.tighten(body)
    if (!data.ok) throw new Error(data.message)
    policyMessage.value = data.message
    await loadPolicies()
  } catch (error) {
    policyMessage.value = error instanceof Error ? error.message : '口径调整失败'
  } finally {
    busy.value = false
  }
}

async function addPair() {
  errorMessage.value = ''
  try {
    const data = await mergeCenterApi.createPair({
      batch_code: batchCode.value,
      entity_code: entityCode.value,
      record_a: pairForm.a,
      record_b: pairForm.b,
      source_a: pairForm.srcA,
      source_b: pairForm.srcB,
      similarity: pairForm.score,
    })
    if (!data.ok) throw new Error(data.message)
    notice.value = data.message
    pairForm.a = ''
    pairForm.b = ''
    await loadPairs()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '候选对登记失败'
  }
}

async function claim(g: JsonRecord) {
  claimMessages[g.id] = '领用中…'
  try {
    const data = await mergeCenterApi.claim(g.id)
    if (!data.ok) throw new Error(data.message)
    claimMessages[g.id] = data.message
    await loadGroups()
  } catch (error) {
    claimMessages[g.id] = error instanceof Error ? error.message : '领用失败'
  }
}

function gotoMerge(g: JsonRecord) {
  void router.push({ path: '/golden_merge', query: { group: String(g.id) } })
}

async function loadTrace(code: string) {
  const data = await mergeCenterApi.trace(code)
  if (!data.ok) {
    errorMessage.value = data.message
    return
  }
  trace.value = data
}

async function checkBatch(b: JsonRecord) {
  batchCode.value = String(b.检测批次)
  await refreshAll()
  await loadTrace(String(b.检测批次))
}

onMounted(async () => {
  const qBatch = route.query.batch
  if (typeof qBatch === 'string' && qBatch) batchCode.value = qBatch
  const qEntity = route.query.entity
  if (typeof qEntity === 'string' && qEntity) entityCode.value = qEntity
  await loadBatches()
  // loadBatches 已保证当前 batchCode 落在真实批次上（优先保留 DUP-CUST-094）。
  await Promise.all([loadPolicies(), refreshAll()])
})
</script>

<style scoped>
.mc-panel { display: flex; flex-direction: column; gap: 12px; margin: 12px 0; }
.mc-card { background: #fff; border: 1px solid var(--border); border-radius: 10px; padding: 14px 16px; }
.mc-card-head { display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap; }
.mc-card-head h3 { margin: 0; font-size: 15px; }
.mc-inline { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
.mc-hint { font-size: 12.5px; color: var(--muted); line-height: 1.7; margin: 8px 0; }
.mc-table { margin-top: 8px; }
.mc-table-scroll { overflow-x: auto; }
.mc-form { display: flex; gap: 10px; align-items: flex-end; flex-wrap: wrap; margin-top: 10px; padding: 10px; background: #f8fafc; border-radius: 8px; }
.mc-form label { display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: var(--muted); }
.mc-input { border: 1px solid var(--border); border-radius: 6px; padding: 6px 8px; font-size: 13px; min-width: 160px; }
.mc-w100 { width: 100px; min-width: 100px; }
.mc-count-badge { display: inline-block; margin-left: 6px; background: rgba(255,255,255,.25); border-radius: 999px; padding: 0 7px; font-size: 12px; }
.mc-w120 { width: 120px; min-width: 120px; }
.mc-w200 { width: 220px; min-width: 200px; }
.mc-mini-label { font-size: 12px; color: var(--muted); display: flex; flex-direction: column; gap: 3px; }
.mc-muted { color: var(--muted); font-size: 12px; }
.mc-ok { color: #15803d; font-size: 13px; }
.error-text { font-size: 13px; }
.mc-reason { max-width: 360px; font-size: 12.5px; line-height: 1.6; }
.mc-row-actions { display: flex; flex-direction: column; gap: 4px; white-space: nowrap; }
.threshold-line { font-size: 12.5px; line-height: 1.7; }
.tag { display: inline-block; padding: 1px 8px; border-radius: 999px; font-size: 12px; border: 1px solid transparent; white-space: nowrap; }
.tag-ok { background: #dcfce7; color: #15803d; border-color: #86efac; }
.tag-bad { background: #fee2e2; color: #b42318; border-color: #fca5a5; }
.tag-wait { background: #f1f5f9; color: #475569; border-color: #cbd5e1; }
.tag-current { background: #dbeafe; color: #1d4ed8; border-color: #93c5fd; }
.tag-history { background: #f5f5f4; color: #78716c; border-color: #d6d3d1; }
.mc-banner { border-radius: 8px; padding: 10px 12px; margin: 10px 0; display: flex; flex-direction: column; gap: 6px; font-size: 13px; }
.banner-ok { background: #f0fdf4; border: 1px solid #86efac; }
.banner-warn { background: #fffbeb; border: 1px solid #fcd34d; }
.mc-reason-list { margin: 4px 0; padding-left: 18px; display: flex; flex-direction: column; gap: 4px; }
.mc-sym { margin-top: 4px; color: #1d4ed8; font-size: 12px; }
.mc-group-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(360px, 1fr)); gap: 10px; margin-top: 8px; }
.mc-group-card { border: 1px solid var(--border); border-radius: 8px; padding: 10px 12px; display: flex; flex-direction: column; gap: 6px; font-size: 13px; }
.mc-group-title { display: flex; justify-content: space-between; align-items: center; }
.mc-group-actions { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; margin-top: 4px; }
.mc-batch-list { display: flex; flex-wrap: wrap; gap: 8px; margin: 8px 0; }
.mc-batch-chip { border: 1px solid var(--border); background: #f8fafc; border-radius: 999px; padding: 3px 10px; font-size: 12.5px; display: inline-flex; gap: 6px; align-items: center; }
.mc-trace { border-top: 1px dashed var(--border); padding-top: 10px; margin-top: 8px; }
.mc-trace-cols { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }
.mc-trace ul { font-size: 12.5px; line-height: 1.7; padding-left: 18px; }
.mc-audit { max-height: 220px; overflow-y: auto; }
@media (max-width: 1100px) { .mc-trace-cols { grid-template-columns: 1fr; } }
</style>
