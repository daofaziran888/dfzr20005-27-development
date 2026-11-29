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

    <form v-if="meta.key === 'honey_handover'" class="filter-bar" @submit.prevent="loadSummary">
      <label class="filter-item">
        <span>采收批次ID</span>
        <input v-model="summaryExtractId" data-testid="summary-extract-id" placeholder="输入采收批次ID核对" />
      </label>
      <button class="btn" data-testid="summary-query" type="submit">核对采收去向</button>
    </form>

    <section v-if="handoverSummary" class="stat-row" data-testid="handover-summary">
      <article class="stat-card">
        <span class="stat-label">原蜜脾数量</span>
        <strong class="stat-value">{{ handoverSummary.原蜜脾数量 }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">累计已确认框数</span>
        <strong class="stat-value">{{ handoverSummary.累计已确认框数 }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">剩余待加工</span>
        <strong class="stat-value">{{ handoverSummary.剩余待加工 }}</strong>
      </article>
      <article class="stat-card" style="grid-column: 1 / -1">
        <span class="stat-label">工位加工汇总（实际设备/框数/时段）</span>
        <table class="data-table">
          <thead>
            <tr><th>加工设备</th><th>处理框数</th><th>已确认框数</th><th>开工时间</th><th>停机时间</th><th>复机时间</th></tr>
          </thead>
          <tbody>
            <tr v-for="row in handoverSummary.工位加工汇总" :key="row.加工设备">
              <td>{{ row.加工设备 }}</td>
              <td>{{ row.处理框数 }}</td>
              <td>{{ row.已确认框数 }}</td>
              <td>{{ row.开工时间 || '—' }}</td>
              <td>{{ row.停机时间 || '—' }}</td>
              <td>{{ row.复机时间 || '—' }}</td>
            </tr>
            <tr v-if="!handoverSummary.工位加工汇总.length">
              <td colspan="6" class="empty-state">该采收批次暂无加工记录</td>
            </tr>
          </tbody>
        </table>
      </article>
    </section>
    <p v-if="summaryError" class="error-text">{{ summaryError }}</p>

    <table class="data-table">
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
    </table>

    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记{{ meta.entity }}</h3>
        <label v-for="field in createFields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="createValues[field]" :data-testid="`create-${field}`" required />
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
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  createEntry,
  downloadEntries,
  listEntries,
  loadHandoverSummary,
  moduleMeta,
  runAction as applyAction,
} from '@/api/backend-service'
import type { HandoverSummary } from '@/api/backend-service'
import type { EntryRow } from '@/data/types'

const props = defineProps<{ moduleKey: string }>()
const meta = moduleMeta(props.moduleKey)
const createFields = meta.fields.filter((field) => !meta.createHiddenFields?.includes(field))
const rows = ref<EntryRow[]>([])
const total = ref(0)
const errorMessage = ref('')
const filters = ref<Record<string, string>>({})
const filterFields = meta.fields.slice(0, 3)
const showCreate = ref(false)
const creating = ref(false)
const createValues = ref<Record<string, string>>({})
const summaryExtractId = ref('')
const handoverSummary = ref<HandoverSummary | null>(null)
const summaryError = ref('')
const stats = computed(() => {
  // 设备维护第三张卡片统计检修停用工位（设备状态而非单据状态）。
  if (meta.key === 'equip_maint') {
    return [
      { label: meta.metrics[0], value: total.value },
      { label: meta.metrics[1], value: rows.value.filter((row) => row.status === meta.statuses[1]).length },
      { label: meta.metrics[2], value: rows.value.filter((row) => row['设备状态'] === '检修停用').length },
    ]
  }
  // 在制采收交接：第三张卡片统计已完结交接单。
  if (meta.key === 'honey_handover') {
    return [
      { label: meta.metrics[0], value: total.value },
      { label: meta.metrics[1], value: rows.value.filter((row) => row.status === '待重派').length },
      { label: meta.metrics[2], value: rows.value.filter((row) => row.status === '已完结').length },
    ]
  }
  // 采收加工记录：第三张卡片统计已确认记录。
  if (meta.key === 'honey_work_log') {
    return [
      { label: meta.metrics[0], value: total.value },
      { label: meta.metrics[1], value: rows.value.filter((row) => row.status === '加工中').length },
      { label: meta.metrics[2], value: rows.value.filter((row) => row.status === '已确认').length },
    ]
  }
  return [
    { label: meta.metrics[0], value: total.value },
    { label: meta.metrics[1], value: rows.value.filter((row) => row.status === meta.statuses[1]).length },
    {
      label: meta.metrics[2],
      value: rows.value.filter((row) => String(row.status) === meta.statuses[meta.statuses.length - 1]).length,
    },
  ]
})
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
  createValues.value = Object.fromEntries(createFields.map((field) => [field, '']))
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
    if (meta.key === 'honey_handover' && handoverSummary.value) {
      summaryExtractId.value = String(handoverSummary.value.采收批次)
      await loadSummary()
    }
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
  }
}

async function loadSummary() {
  summaryError.value = ''
  const extractId = Number(summaryExtractId.value)
  if (!Number.isInteger(extractId) || extractId <= 0) {
    summaryError.value = '请输入有效的采收批次ID'
    handoverSummary.value = null
    return
  }
  try {
    handoverSummary.value = await loadHandoverSummary(extractId)
  } catch (error) {
    handoverSummary.value = null
    summaryError.value = error instanceof Error ? error.message : '交接汇总读取失败'
  }
}

async function reload() {
  errorMessage.value = ''
  try {
    const payload = await listEntries(meta.key, filters.value)
    rows.value = payload.items
    total.value = payload.total
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '业务列表读取失败'
  }
}

onMounted(reload)
</script>
