<template>
  <div class="accounting-codes-bar mt-2 pt-2 border-t">
    <div class="d-flex align-center justify-space-between flex-wrap ga-2 mb-1">
      <span class="text-caption font-weight-medium text-medium-emphasis d-inline-flex align-center ga-1">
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
          Исправлено вручную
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

    <v-row dense>
      <v-col cols="12" md="4">
        <v-autocomplete
          :model-value="item.okpd2_code ?? null"
          :items="okpd2SelectItems"
          item-title="title"
          item-value="code"
          :no-filter="true"
          :loading="okpd2Loading"
          label="ОКПД2"
          placeholder="Код или название ОКПД2..."
          variant="outlined"
          density="compact"
          clearable
          hide-details
          :disabled="!canEdit"
          :menu-props="{ maxWidth: 540 }"
          @update:search="onOkpd2Search"
          @update:model-value="(v: string | null) => onCodeChange('okpd2_code', v)"
        >
          <template #item="{ item: opt, props: itemProps }">
            <v-list-item v-bind="itemProps" :title="undefined">
              <template #title>
                <span class="codes-wrap-text">{{ opt.raw.title }}</span>
              </template>
            </v-list-item>
          </template>
          <template #no-data>
            <v-list-item>
              <v-list-item-title class="text-caption text-medium-emphasis">
                Введите минимум 2 символа для поиска ОКПД2
              </v-list-item-title>
            </v-list-item>
          </template>
        </v-autocomplete>
      </v-col>

      <v-col cols="12" md="4">
        <v-autocomplete
          :model-value="item.kosgu_code ?? null"
          :items="kosguSelectItems"
          item-title="title"
          item-value="code"
          :loading="catalogLoading"
          label="КОСГУ"
          placeholder="Выберите КОСГУ..."
          variant="outlined"
          density="compact"
          clearable
          hide-details
          :disabled="!canEdit"
          :menu-props="{ maxWidth: 520 }"
          @update:model-value="(v: string | null) => onCodeChange('kosgu_code', v)"
        >
          <template #item="{ item: opt, props: itemProps }">
            <v-list-item v-bind="itemProps" :title="undefined">
              <template #title>
                <span class="codes-wrap-text">{{ opt.raw.title }}</span>
              </template>
            </v-list-item>
          </template>
        </v-autocomplete>
      </v-col>

      <v-col cols="12" md="4">
        <v-combobox
          :model-value="item.debit_account ?? null"
          :items="debitSelectItems"
          item-title="title"
          item-value="code"
          :return-object="false"
          :loading="catalogLoading"
          label="Счёт дебета (АО-1)"
          placeholder="Счёт или введите свой..."
          variant="outlined"
          density="compact"
          clearable
          hide-details
          :disabled="!canEdit"
          :menu-props="{ maxWidth: 520 }"
          @update:model-value="(v: unknown) => onCodeChange('debit_account', extractCode(v))"
        >
          <template #selection="{ item: sel }">
            <span class="text-truncate">{{ sel.raw?.title || sel.title || sel.value }}</span>
          </template>
          <template #item="{ item: opt, props: itemProps }">
            <v-list-item v-bind="itemProps" :title="undefined">
              <template #title>
                <span class="codes-wrap-text">{{ opt.raw.title }}</span>
              </template>
              <template v-if="opt.raw.group" #subtitle>
                <span class="text-caption">{{ opt.raw.group }}</span>
              </template>
            </v-list-item>
          </template>
        </v-combobox>
      </v-col>
    </v-row>
  </div>
</template>

<script setup lang="ts">
import { computed, onScopeDispose, ref, watch } from 'vue'
import { apiFetch } from '@/api'
import { useAuthStore } from '@/stores/auth'
import { ADMIN_ROLES } from '@/constants/roles'
import { useAccountingCodesCatalog } from '@/composables/useAccountingCodesCatalog'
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
  ensureOkpd2Option,
} = useAccountingCodesCatalog()

const saving = ref(false)
const saveError = ref(false)
const justSaved = ref(false)
let _savedTimer: ReturnType<typeof setTimeout> | null = null

const hasAnyCode = computed(() =>
  !!(props.item.okpd2_code || props.item.kosgu_code || props.item.debit_account),
)

const okpd2SelectItems = computed(() => {
  const mapped = okpd2Options.value.map(o => ({
    code: o.code,
    name: o.name,
    title: o.name && o.name !== o.code ? `${o.code} — ${o.name}` : o.code,
  }))
  const cur = (props.item.okpd2_code || '').trim()
  if (cur && !mapped.some(o => o.code === cur)) {
    mapped.unshift({ code: cur, name: cur, title: cur })
  }
  return mapped
})

const kosguSelectItems = computed(() => {
  const mapped = kosguOptions.value.map(k => ({
    code: k.code,
    name: k.name,
    title: k.name ? `${k.code} — ${k.name}` : k.code,
  }))
  const cur = (props.item.kosgu_code || '').trim()
  if (cur && !mapped.some(k => k.code === cur)) {
    mapped.unshift({ code: cur, name: '', title: cur })
  }
  return mapped
})

const debitSelectItems = computed(() => {
  const mapped = debitAccountOptions.value.map(d => ({
    code: d.code,
    name: d.name,
    group: d.group,
    title: d.name ? `${d.code} — ${d.name}` : d.code,
  }))
  const cur = (props.item.debit_account || '').trim()
  if (cur && !mapped.some(d => d.code === cur)) {
    mapped.unshift({ code: cur, name: '', group: undefined, title: cur })
  }
  return mapped
})

watch(
  () => props.item.okpd2_code,
  (code) => {
    if (code) void ensureOkpd2Option(code)
  },
  { immediate: true },
)

function onOkpd2Search(q: string) {
  const cur = props.item.okpd2_code
  const curObj = cur ? okpd2SelectItems.value.find(o => o.code === cur) : null
  if (curObj && q === curObj.title) return
  searchOkpd2(q, cur)
}

function extractCode(v: unknown): string | null {
  if (v == null) return null
  if (typeof v === 'object') {
    const raw = (v as any).code ?? (v as any).value ?? ''
    const clean = String(raw).trim()
    return clean || null
  }
  const clean = String(v).trim()
  return clean || null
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
.accounting-codes-bar { border-top-color: rgba(0, 0, 0, 0.08) !important; }
.codes-wrap-text { white-space: normal; word-break: break-word; line-height: 1.35; font-size: 13px; }
</style>
