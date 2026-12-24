<template>
  <div class="accounting-codes-bar mt-3 pt-3">
    <div class="d-flex align-center justify-space-between flex-wrap ga-2 mb-2">
      <span class="accounting-codes-title text-caption font-weight-medium d-inline-flex align-center ga-1">
        <v-icon size="14">mdi-calculator-variant-outline</v-icon>
        Бухгалтерские коды (АО-1)
      </span>
      <div class="d-flex align-center ga-2">
        <span v-if="saving" class="text-caption text-medium-emphasis d-inline-flex align-center ga-1">
          <v-progress-circular indeterminate size="12" width="2" color="primary" />
          Сохранение…
        </span>
        <v-chip v-else-if="saveError" size="x-small" color="error" variant="tonal" prepend-icon="mdi-alert-circle-outline">
          Ошибка сохранения
        </v-chip>
        <v-chip v-else-if="justSaved" size="x-small" color="success" variant="tonal" prepend-icon="mdi-check">
          Сохранено
        </v-chip>
        <v-chip
          v-if="item.codes_locked_by_user === true"
          size="x-small"
          color="teal"
          variant="tonal"
          prepend-icon="mdi-account-check-outline"
        >
          Вручную
        </v-chip>
        <v-chip
          v-else-if="hasAnyCode"
          size="x-small"
          color="deep-purple"
          variant="tonal"
          prepend-icon="mdi-robot-outline"
        >
          ИИ
        </v-chip>
      </div>
    </div>

    <div class="accounting-codes-grid">
      <div class="ref-field-group">
        <div class="ref-field-label">ОКПД2</div>
        <v-autocomplete
          :model-value="item.okpd2_code ?? null"
          :items="okpd2SelectItems"
          item-title="title"
          item-value="code"
          :item-props="groupedItemProps"
          :no-filter="true"
          :loading="okpd2Loading"
          placeholder="Код или название ОКПД2..."
          variant="outlined"
          density="compact"
          clearable
          hide-details
          :disabled="!canEdit"
          :menu-props="{ maxWidth: 560, maxHeight: 380 }"
          @update:focused="onOkpd2Focus"
          @update:menu="onOkpd2Menu"
          @update:search="onOkpd2Search"
          @update:model-value="(v: string | null) => onCodeChange('okpd2_code', v)"
        >
          <template #item="{ item: opt, props: itemProps }">
            <template v-if="opt.raw?.isGroupHeader">
              <v-divider v-if="!opt.raw.isFirstGroup" class="my-1" />
              <v-list-subheader class="codes-group-header text-caption font-weight-bold text-primary">
                {{ opt.raw.title }}
              </v-list-subheader>
            </template>
            <v-list-item v-else v-bind="itemProps" :title="undefined">
              <template #title>
                <span class="codes-wrap-text">{{ opt.raw.title }}</span>
              </template>
            </v-list-item>
          </template>
          <template #no-data>
            <v-list-item>
              <v-list-item-title class="text-caption text-medium-emphasis">
                {{ okpd2Loading ? 'Поиск ОКПД2…' : 'Совпадений ОКПД2 не найдено' }}
              </v-list-item-title>
            </v-list-item>
          </template>
        </v-autocomplete>
      </div>

      <div class="ref-field-group">
        <div class="ref-field-label">КОСГУ</div>
        <v-autocomplete
          :model-value="item.kosgu_code ?? null"
          :items="kosguSelectItems"
          item-title="title"
          item-value="code"
          :item-props="groupedItemProps"
          :no-filter="true"
          :loading="catalogLoading"
          placeholder="Выберите КОСГУ..."
          variant="outlined"
          density="compact"
          clearable
          hide-details
          :disabled="!canEdit"
          :menu-props="{ maxWidth: 540, maxHeight: 380 }"
          @update:search="onKosguSearch"
          @update:menu="(open: boolean) => { if (!open) kosguSearch = '' }"
          @update:model-value="(v: string | null) => onCodeChange('kosgu_code', v)"
        >
          <template #item="{ item: opt, props: itemProps }">
            <template v-if="opt.raw?.isGroupHeader">
              <v-divider v-if="!opt.raw.isFirstGroup" class="my-1" />
              <v-list-subheader class="codes-group-header text-caption font-weight-bold text-primary">
                {{ opt.raw.title }}
              </v-list-subheader>
            </template>
            <v-list-item v-else v-bind="itemProps" :title="undefined">
              <template #title>
                <span class="codes-wrap-text">{{ opt.raw.title }}</span>
              </template>
            </v-list-item>
          </template>
        </v-autocomplete>
      </div>

      <div class="ref-field-group">
        <div class="ref-field-label">Счёт дебета (АО-1)</div>
        <v-combobox
          :model-value="item.debit_account ?? null"
          :items="debitSelectItems"
          item-title="title"
          item-value="code"
          :item-props="groupedItemProps"
          :no-filter="true"
          :return-object="false"
          :loading="catalogLoading"
          placeholder="Счёт или введите свой..."
          variant="outlined"
          density="compact"
          clearable
          hide-details
          :disabled="!canEdit"
          :menu-props="{ maxWidth: 540, maxHeight: 380 }"
          @update:search="onDebitSearch"
          @update:menu="(open: boolean) => { if (!open) debitSearch = '' }"
          @update:model-value="(v: unknown) => onCodeChange('debit_account', extractCode(v))"
        >
          <template #selection="{ item: sel }">
            <span class="text-truncate">{{ sel.raw?.title || sel.title || sel.value }}</span>
          </template>
          <template #item="{ item: opt, props: itemProps }">
            <template v-if="opt.raw?.isGroupHeader">
              <v-divider v-if="!opt.raw.isFirstGroup" class="my-1" />
              <v-list-subheader class="codes-group-header text-caption font-weight-bold text-primary">
                {{ opt.raw.title }}
              </v-list-subheader>
            </template>
            <v-list-item v-else v-bind="itemProps" :title="undefined">
              <template #title>
                <span class="codes-wrap-text">{{ opt.raw.title }}</span>
              </template>
              <template v-if="opt.raw.group" #subtitle>
                <span class="text-caption text-medium-emphasis">{{ opt.raw.group }}</span>
              </template>
            </v-list-item>
          </template>
        </v-combobox>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onScopeDispose, ref, watch } from 'vue'
import { apiFetch } from '@/api'
import { useAuthStore } from '@/stores/auth'
import { ADMIN_ROLES } from '@/constants/roles'
import {
  resolveKosguGroup,
  resolveOkpd2Group,
  useAccountingCodesCatalog,
} from '@/composables/useAccountingCodesCatalog'
import type { AccountingCodesPatchResponse } from '@/components/items/types'

type CodeField = 'okpd2_code' | 'kosgu_code' | 'debit_account'

const props = defineProps<{
  item: {
    id?: number
    okpd2_code?: string | null
    kosgu_code?: string | null
    debit_account?: string | null
    codes_locked_by_user?: boolean
  }
  purchaseId?: number | null
  readonly?: boolean
  canEditCodes?: boolean
}>()

const emit = defineEmits<{
  'codes-updated': [payload: { okpd2_code: string | null; kosgu_code: string | null; debit_account: string | null; codes_locked_by_user: boolean }]
}>()

const authStore = useAuthStore()
const userRole = computed(() => authStore.userRole || localStorage.getItem('user_role') || '')
const isAccountantOrAdmin = computed(() =>
  userRole.value === 'accountant' || ADMIN_ROLES.includes(userRole.value as typeof ADMIN_ROLES[number]),
)
const canEdit = computed(() => {
  if (props.canEditCodes !== undefined) return props.canEditCodes
  return !props.readonly || isAccountantOrAdmin.value
})

const {
  kosguOptions,
  debitAccountOptions,
  catalogLoading,
  okpd2Options,
  okpd2Loading,
  searchOkpd2,
  showBaseOkpd2,
  ensureBaseOkpd2Loaded,
  ensureOkpd2Option,
} = useAccountingCodesCatalog()

const saving = ref(false)
const saveError = ref(false)
const justSaved = ref(false)
const kosguSearch = ref('')
const debitSearch = ref('')
let _savedTimer: ReturnType<typeof setTimeout> | null = null

const hasAnyCode = computed(() =>
  !!(props.item.okpd2_code || props.item.kosgu_code || props.item.debit_account),
)

interface SelectEntry {
  code: string
  title: string
  group?: string
  isGroupHeader?: boolean
  isFirstGroup?: boolean
}

function groupedItemProps(rawItem: SelectEntry) {
  return rawItem?.isGroupHeader ? { disabled: true } : {}
}

function buildGroupedItems(rows: SelectEntry[]): SelectEntry[] {
  const byGroup = new Map<string, SelectEntry[]>()
  for (const row of rows) {
    const grp = row.group || 'Прочее'
    const bucket = byGroup.get(grp)
    if (bucket) bucket.push(row)
    else byGroup.set(grp, [row])
  }
  const out: SelectEntry[] = []
  let first = true
  for (const [groupName, items] of byGroup.entries()) {
    out.push({
      code: `__grp__${groupName}`,
      title: groupName,
      isGroupHeader: true,
      isFirstGroup: first,
    })
    first = false
    out.push(...items)
  }
  return out
}

function formatCodeTitle(code: string, name?: string | null): string {
  return name && name !== code ? `${code} — ${name}` : code
}

function matchesSearch(entry: SelectEntry, q: string): boolean {
  const needle = q.trim().toLowerCase()
  if (!needle) return true
  return (
    entry.code.toLowerCase().includes(needle)
    || entry.title.toLowerCase().includes(needle)
    || (entry.group || '').toLowerCase().includes(needle)
  )
}

const okpd2SelectItems = computed<SelectEntry[]>(() => {
  const mapped: SelectEntry[] = okpd2Options.value.map(o => ({
    code: o.code,
    title: formatCodeTitle(o.code, o.name),
    group: resolveOkpd2Group(o),
  }))
  const cur = (props.item.okpd2_code || '').trim()
  if (cur && !mapped.some(o => o.code === cur)) {
    mapped.unshift({
      code: cur,
      title: cur,
      group: resolveOkpd2Group({ code: cur }),
    })
  }
  return buildGroupedItems(mapped)
})

const kosguSelectItems = computed<SelectEntry[]>(() => {
  const all: SelectEntry[] = kosguOptions.value.map(k => ({
    code: k.code,
    title: formatCodeTitle(k.code, k.name),
    group: resolveKosguGroup(k),
  }))
  const cur = (props.item.kosgu_code || '').trim()
  if (cur && !all.some(k => k.code === cur)) {
    all.unshift({
      code: cur,
      title: cur,
      group: resolveKosguGroup({ code: cur }),
    })
  }
  const filtered = all.filter(item => matchesSearch(item, kosguSearch.value))
  return buildGroupedItems(filtered)
})

const debitSelectItems = computed<SelectEntry[]>(() => {
  const all: SelectEntry[] = debitAccountOptions.value.map(d => ({
    code: d.code,
    title: formatCodeTitle(d.code, d.name),
    group: d.group || 'Прочие счета',
  }))
  const cur = (props.item.debit_account || '').trim()
  if (cur && !all.some(d => d.code === cur)) {
    all.unshift({ code: cur, title: cur, group: 'Прочие счета' })
  }
  const filtered = all.filter(item => matchesSearch(item, debitSearch.value))
  return buildGroupedItems(filtered)
})

watch(
  () => props.item.okpd2_code,
  (code) => {
    if (code) void ensureOkpd2Option(code)
  },
  { immediate: true },
)

function isSelectedTitle(q: string, code: string | null | undefined, items: SelectEntry[]): boolean {
  const clean = (q || '').trim()
  if (!clean) return false
  const cur = (code || '').trim()
  if (!cur) return false
  if (clean === cur) return true
  const curObj = items.find(o => !o.isGroupHeader && o.code === cur)
  return !!(curObj && clean === curObj.title)
}

function onOkpd2Focus(focused: boolean) {
  if (focused) void ensureBaseOkpd2Loaded(props.item.okpd2_code)
}

function onOkpd2Menu(open: boolean) {
  if (open) showBaseOkpd2(props.item.okpd2_code)
}

function onOkpd2Search(q: string) {
  const cur = props.item.okpd2_code
  if (isSelectedTitle(q, cur, okpd2SelectItems.value)) {
    showBaseOkpd2(cur)
    return
  }
  searchOkpd2(q, cur)
}

function onKosguSearch(q: string) {
  kosguSearch.value = isSelectedTitle(q, props.item.kosgu_code, kosguSelectItems.value) ? '' : (q || '')
}

function onDebitSearch(q: string) {
  debitSearch.value = isSelectedTitle(q, props.item.debit_account, debitSelectItems.value) ? '' : (q || '')
}

function extractCode(v: unknown): string | null {
  if (v == null) return null
  if (typeof v === 'object') {
    const raw = (v as any).code ?? (v as any).value ?? ''
    const clean = String(raw).trim()
    return !clean || clean.startsWith('__grp__') ? null : clean
  }
  const clean = String(v).trim()
  return !clean || clean.startsWith('__grp__') ? null : clean
}

async function onCodeChange(field: CodeField, value: string | null) {
  const normalized = value ? value.trim() || null : null
  const current = (props.item[field] ?? null) || null
  if (normalized === current) return

  props.item[field] = normalized
  saveError.value = false

  if (props.purchaseId && props.item.id) {
    saving.value = true
    justSaved.value = false
    if (_savedTimer) {
      clearTimeout(_savedTimer)
      _savedTimer = null
    }
    try {
      const res = await apiFetch<AccountingCodesPatchResponse>(
        `/purchases/${props.purchaseId}/items/${props.item.id}/accounting-codes`,
        {
          method: 'PATCH',
          body: {
            okpd2_code: props.item.okpd2_code ?? null,
            kosgu_code: props.item.kosgu_code ?? null,
            debit_account: props.item.debit_account ?? null,
          },
        },
      )
      props.item.okpd2_code = res.okpd2_code ?? null
      props.item.kosgu_code = res.kosgu_code ?? null
      props.item.debit_account = res.debit_account ?? null
      props.item.codes_locked_by_user = res.codes_locked_by_user ?? true
      justSaved.value = true
      _savedTimer = setTimeout(() => { justSaved.value = false }, 2000)
    } catch {
      saveError.value = true
    } finally {
      saving.value = false
    }
  } else {
    props.item.codes_locked_by_user = true
  }

  emit('codes-updated', {
    okpd2_code: props.item.okpd2_code ?? null,
    kosgu_code: props.item.kosgu_code ?? null,
    debit_account: props.item.debit_account ?? null,
    codes_locked_by_user: !!props.item.codes_locked_by_user,
  })
}

onScopeDispose(() => {
  if (_savedTimer) {
    clearTimeout(_savedTimer)
    _savedTimer = null
  }
})
</script>

<style scoped>
.accounting-codes-bar { border-top: 1px solid rgba(var(--v-border-color), var(--v-border-opacity)); }
.v-theme--dark .accounting-codes-bar { border-top-color: rgba(255, 255, 255, 0.12); }
.accounting-codes-bar :deep(.v-field) { border-radius: 4px !important; height: 36px !important; min-height: 36px !important; }
.accounting-codes-bar :deep(.v-field__outline__start) { border-radius: 4px 0 0 4px !important; }
.accounting-codes-bar :deep(.v-field__outline__end) { border-radius: 0 4px 4px 0 !important; }
.v-theme--dark .accounting-codes-bar :deep(.v-field) { background: #0f131a; }
.v-theme--dark .accounting-codes-bar :deep(.v-field:not(.v-field--focused):not(.v-field--error) .v-field__outline) { color: rgba(255, 255, 255, 0.12); --v-field-border-opacity: 1; }
.accounting-codes-bar :deep(.v-input) { --v-input-control-height: 36px; --v-field-padding-top: 0px; --v-field-padding-bottom: 0px; }
.accounting-codes-bar :deep(.v-field__input) { min-height: 36px !important; height: 36px !important; padding-top: 0 !important; padding-bottom: 0 !important; flex-wrap: nowrap; overflow: hidden; align-items: center; font-size: 13px; }
.accounting-codes-bar :deep(.v-autocomplete__selection) { max-width: 100%; min-width: 0; overflow: hidden; }
.accounting-codes-bar :deep(.v-autocomplete__selection-text) { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: 13px; }
.accounting-codes-bar :deep(input) { font-size: 13px; }
.ref-field-label { font-size: 11px; line-height: 1.2; margin-bottom: 4px; color: rgba(var(--v-theme-on-surface), 0.62); }
.v-theme--dark .ref-field-label { color: #94a3b8; }
.accounting-codes-title { color: rgba(var(--v-theme-on-surface), 0.72); }
.v-theme--dark .accounting-codes-title { color: #94a3b8; }
.accounting-codes-grid { display: grid; grid-template-columns: minmax(0, 1.4fr) minmax(0, 1.2fr) minmax(0, 1fr); gap: 12px; align-items: start; }
@media (max-width: 959.98px) { .accounting-codes-grid { grid-template-columns: 1fr; } }
.codes-wrap-text { white-space: normal; word-break: break-word; line-height: 1.35; font-size: 13px; }
.codes-group-header { min-height: 28px !important; padding-top: 4px; padding-bottom: 2px; background: rgba(var(--v-theme-surface), 0.96); letter-spacing: 0.01em; }
</style>
