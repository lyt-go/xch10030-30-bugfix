<template>
  <section class="page" :data-module="meta.key">
    <header class="page-head">
      <div>
        <h2>{{ meta.name }}</h2>
        <p class="page-desc">{{ meta.desc }}</p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="open-create" type="button" @click="openCreate">
          登记{{ meta.entity }}
        </button>
        <button class="btn" data-testid="export" type="button" @click="exportRows">
          导出{{ meta.name }}清单
        </button>
      </div>
    </header>

    <div class="stat-row">
      <article v-for="item in stats" :key="item.label" class="stat-card">
        <span class="stat-label">{{ item.label }}</span>
        <strong class="stat-value">{{ item.value }}</strong>
      </article>
    </div>

    <p class="status-legend">
      <span v-for="item in statusSummary" :key="item.status" class="legend-item">
        {{ item.status }}：{{ item.count }}
      </span>
    </p>

    <form class="filter-bar" @submit.prevent="reload">
      <label v-for="field in filterFields" :key="field" class="filter-item">
        <span>{{ field }}</span>
        <input v-model="filters[field]" :data-testid="`filter-${field}`" :placeholder="`按${field}检索`" />
      </label>
      <button class="btn" data-testid="query" type="submit">查询</button>
      <button class="btn ghost" data-testid="reset" type="button" @click="resetFilters">重置条件</button>
    </form>

    <div class="table-scroll"><table class="data-table">
      <thead>
        <tr>
          <th v-for="column in meta.fields" :key="column">{{ column }}</th>
          <th>当前状态</th>
          <th>可执行动作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in rows" :key="String(row.id)" :data-testid="`row-${row.id}`" :data-status="String(row.status)">
          <td v-for="column in meta.fields" :key="column">{{ row[column] ?? '—' }}</td>
          <td>{{ row.status }}</td>
          <td class="row-actions">
            <button
              v-for="action in meta.actions"
              :key="action"
              class="link"
              type="button"
              :data-testid="`action-${row.id}-${action}`"
              @click="runAction(action, row)"
            >
              {{ action }}
            </button>
          </td>
        </tr>
        <tr v-if="!rows.length">
          <td :colspan="meta.fields.length + 2" class="empty-state">
            暂无{{ meta.name }}数据，可先登记{{ meta.entity }}
          </td>
        </tr>
      </tbody>
    </table></div>

    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记{{ meta.entity }}</h3>
        <label v-for="field in meta.fields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="createValues[field]" :data-testid="`create-${field}`" :required="meta.fields.slice(0, 3).includes(field)" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '确认登记' }}
          </button>
        </div>
      </form>
    </div>

    <footer class="page-foot">
      <span>共 {{ total }} 条{{ meta.name }}记录</span>
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
    </footer>

    <!-- 科研用途回执：仅在学术成果工作台出现，直接展示可办理的领用凭据。 -->
    <section v-if="meta.key === 'research_pub'" class="receipt-panel" data-testid="receipt-panel">
      <header class="receipt-head">
        <h3>科研用途回执</h3>
        <span class="muted">确认发表会核销本次领用资格；已核销回执作为已发表成果的来源凭据长期保留。</span>
      </header>
      <div v-if="receiptState === 'error'" role="alert" class="error-text">科研用途回执加载失败。</div>
      <div v-else-if="receiptState === 'loading'" role="status">正在加载科研用途回执…</div>
      <div v-else>
        <div v-for="receipt in receipts" :key="receipt.id" class="receipt-row" :data-testid="`receipt-${receipt.id}`">
          <div class="receipt-main">
            <strong>#{{ receipt.id }} {{ receipt.status }}</strong>
            <span>项目号 {{ receipt.项目号 || '—' }}</span>
            <span>藏品 {{ receipt.藏品编号 || '（未校对）' }}</span>
            <span>领用人 {{ receipt.领用人 || '—' }}</span>
            <span class="muted">出刊材料 {{ receipt.出刊材料 || '—' }}</span>
            <span v-if="receipt.成果" class="muted">成果 {{ receipt.成果 }}</span>
          </div>
          <div class="receipt-actions">
            <label class="receipt-code">
              <span>藏品编号</span>
              <input v-model="verifyCodes[receipt.id]" :data-testid="`receipt-code-${receipt.id}`" placeholder="如 ARTI-0001" />
            </label>
            <button
              v-if="receipt.status === '待核对'"
              class="btn"
              type="button"
              :data-testid="`verify-receipt-${receipt.id}`"
              @click="verifyReceipt(receipt.id)"
            >
              核对归属
            </button>
            <button
              v-if="receipt.status === '已消费' || receipt.status === '已作废'"
              class="btn ghost"
              type="button"
              :data-testid="`reissue-receipt-${receipt.id}`"
              @click="reissueReceipt(receipt.id)"
            >
              补办回执
            </button>
          </div>
          <p v-if="receipt.归属快照 && receipt.归属快照['核对依据']" class="receipt-note">
            真实归属：{{ receipt.归属快照['藏品编号'] }} {{ receipt.归属快照['藏品名称'] }}（依据{{ receipt.归属快照['核对依据'] }}）
          </p>
        </div>
        <p v-if="!receipts.length" class="empty-state">暂无科研用途回执</p>
      </div>
    </section>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  createEntry,
  downloadEntries,
  listEntries,
  listResearchReceipts,
  moduleMeta,
  reissueResearchReceipt,
  runAction as applyAction,
  verifyResearchReceipt,
} from '@/api/backend-service'
import type { EntryRow } from '@/data/types'
import type { ResearchReceipt } from '@/api/backend-service'

const props = defineProps<{ moduleKey: string }>()
const meta = moduleMeta(props.moduleKey)
const rows = ref<EntryRow[]>([])
const total = ref(0)
const errorMessage = ref('')
const filters = ref<Record<string, string>>({})
const filterFields = meta.fields.slice(0, 3)
const showCreate = ref(false)
const creating = ref(false)
const createValues = ref<Record<string, string>>({})
const receipts = ref<ResearchReceipt[]>([])
const receiptState = ref<'loading' | 'ready' | 'error'>('loading')
const verifyCodes = ref<Record<number, string>>({})
const stats = computed(() => [
  { label: meta.metrics[0], value: total.value },
  { label: meta.metrics[1], value: rows.value.filter((row) => row.status === meta.statuses[1]).length },
  {
    label: meta.metrics[2],
    value: rows.value.filter((row) => row.status === (meta.statuses.includes('已确认') ? '已确认' : meta.statuses[meta.statuses.length - 1])).length,
  },
])
const statusSummary = computed(() =>
  meta.statuses.map((status) => ({
    status,
    count: rows.value.filter((row) => String(row.status) === status).length,
  })),
)

function resetFilters() {
  filters.value = {}
  void reload()
}

async function exportRows() {
  errorMessage.value = ''
  try {
    await downloadEntries(meta.key, filters.value)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '导出失败'
  }
}

function openCreate() {
  createValues.value = Object.fromEntries(meta.fields.map((field) => [field, '']))
  errorMessage.value = ''
  showCreate.value = true
}

async function submitCreate() {
  creating.value = true
  errorMessage.value = ''
  try {
    const result = await createEntry(meta.key, createValues.value)
    if (!result.ok) throw new Error(result.message)
    showCreate.value = false
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '登记失败'
  } finally {
    creating.value = false
  }
}

async function runAction(action: string, row: EntryRow) {
  errorMessage.value = ''
  try {
    const result = await applyAction(meta.key, Number(row.id), action)
    if (!result.ok) throw new Error(result.message)
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
  }
}

async function loadReceipts() {
  if (meta.key !== 'research_pub') return
  receiptState.value = 'loading'
  try {
    receipts.value = await listResearchReceipts()
    for (const receipt of receipts.value) {
      if (receipt.藏品编号) verifyCodes.value[receipt.id] = receipt.藏品编号
    }
    receiptState.value = 'ready'
  } catch {
    receiptState.value = 'error'
  }
}

async function verifyReceipt(receiptId: number) {
  errorMessage.value = ''
  try {
    const code = verifyCodes.value[receiptId] ?? ''
    const result = await verifyResearchReceipt(receiptId, code)
    if (!result.ok) throw new Error(result.message)
    await loadReceipts()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '回执核对失败'
  }
}

async function reissueReceipt(receiptId: number) {
  errorMessage.value = ''
  try {
    const code = verifyCodes.value[receiptId] ?? ''
    const result = await reissueResearchReceipt(receiptId, code)
    if (!result.ok) throw new Error(result.message)
    await loadReceipts()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '补办失败'
  }
}

let requestNumber = 0
async function reload() {
  const current = ++requestNumber
  errorMessage.value = ''
  try {
    const payload = await listEntries(meta.key, filters.value)
    if (current !== requestNumber) return
    rows.value = payload.items
    total.value = payload.total
  } catch (error) {
    if (current === requestNumber) errorMessage.value = error instanceof Error ? error.message : '业务列表读取失败'
  }
}

onMounted(() => {
  void reload()
  void loadReceipts()
})
</script>

<style scoped>
.receipt-panel {
  margin-top: 24px;
  background: #fff;
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 16px;
}
.receipt-head { display: flex; flex-wrap: wrap; align-items: baseline; gap: 8px; margin-bottom: 8px; }
.receipt-head h3 { margin: 0; font-size: 16px; }
.receipt-row { padding: 10px 0; border-bottom: 1px solid #f0f2f5; }
.receipt-main { display: flex; flex-wrap: wrap; gap: 12px; font-size: 13px; }
.receipt-actions { display: flex; flex-wrap: wrap; gap: 8px; align-items: end; margin-top: 8px; }
.receipt-code { display: flex; gap: 6px; font-size: 12px; align-items: center; }
.receipt-code input { width: 140px; padding: 4px 8px; border: 1px solid var(--border); border-radius: 6px; }
.receipt-note { margin: 6px 0 0; font-size: 12px; color: var(--muted); }
</style>
