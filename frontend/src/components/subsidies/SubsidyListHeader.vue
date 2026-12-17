<template>
  <div class="page-header">
    <div class="page-header-left">
      <v-icon icon="mdi-cash-multiple" size="32" color="#3B82F6" class="mr-3" />
      <div>
        <div class="page-title">Субсидии</div>
        <div class="page-subtitle">Управление субсидиями и распределение бюджета · {{ selectedYear }}</div>
      </div>
    </div>
    <div class="page-header-right">
      <v-chip-group v-if="availableYears.length" v-model="selectedYear" mandatory class="year-chips mr-3">
        <v-chip
          v-for="year in availableYears" :key="year" :value="year"
          filter variant="elevated" color="primary" size="small"
        >{{ year }}</v-chip>
      </v-chip-group>
      <v-btn-toggle v-if="!mobile" v-model="viewMode" mandatory density="comfortable" variant="outlined" divided class="mr-2">
        <v-btn value="table" size="small" icon="mdi-table" title="Таблица" />
        <v-btn value="cards" size="small" icon="mdi-view-grid" title="Карточки" />
      </v-btn-toggle>
      <RegistryExportButton
        title="Реестр субсидий"
        :get-columns="getSubsidyExportColumns"
        :get-rows="getSubsidyExportRows"
        :get-capture-el="() => registryArea"
        class="mr-2"
        @error="(m: string) => showSnack(m, 'error')"
      />
      <v-btn
        v-if="canEditFeo"
        variant="outlined" prepend-icon="mdi-download-outline" class="mr-2"
        title="Единый шаблон импорта (.xlsx): все варианты (план ФЭО, выгрузка, факт и этапы GoodsService) на разных листах"
        @click="ctx.downloadFeoTemplate()"
      >
        Шаблон ФЭО
      </v-btn>
      <v-btn
        variant="tonal" color="indigo" prepend-icon="mdi-chart-timeline-variant" class="mr-2"
        title="Построить помесячный прогноз расходов и контрактации"
        @click="goToForecast"
      >
        Сделать прогноз
      </v-btn>
      <v-btn
        variant="outlined" color="teal" prepend-icon="mdi-microsoft-excel" class="mr-2"
        :disabled="!ctx.selectedSubsidy.value"
        :loading="exportingCumulative"
        :title="ctx.selectedSubsidy.value ? 'Выгрузка нарастающих показателей по субсидии в Excel' : 'Выберите субсидию в списке для выгрузки нарастающих показателей'"
        @click="downloadCumulativeExcel"
      >
        Нарастающие (Excel)
      </v-btn>
      <v-btn color="primary" prepend-icon="mdi-plus" @click="addOpen = true">
        Добавить
      </v-btn>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { useRouter } from 'vue-router'
import { exportSubsidyCumulativeXlsx } from '@/api/forecasts'
import { useToast, type ToastType } from '@/composables/useToast'
import { useAuthStore } from '@/stores/auth'
import { ACTIONS } from '@/constants/permissionActions'
import RegistryExportButton from '@/components/RegistryExportButton.vue'
import { useSubsidyDetailCtx } from '@/composables/subsidies/useSubsidyDetail'
import { useSubsidyList } from '@/composables/subsidies/useSubsidyList'

// registryArea — элемент, который скриншотит RegistryExportButton (сама таблица/
// карточки списка субсидий — в SubsidyListTable.vue/SubsidyCardsGrid.vue,
// рендерятся ПОСЛЕ этого компонента внутри одного div-обёртки в SubsidiesView.vue).
// Ref на сам div остаётся в SubsidiesView.vue (там же `<div ref="registryArea">`);
// сюда передаётся read-only пропом — в отличие от остального состояния списка,
// DOM-элемент не нужен нигде, кроме этой кнопки, заводить его в useSubsidyList()
// незачем.
const props = defineProps<{ registryArea: HTMLElement | null }>()
const registryArea = computed(() => props.registryArea)

const addOpen = defineModel<boolean>('addOpen', { default: false })

const ctx = useSubsidyDetailCtx()
// useSubsidyList() БЕЗ ctx — переиспользует singleton, уже построенный
// SubsidiesView.vue (build(ctx) там вызывается первым, до монтирования этого
// дочернего компонента). Раньше здесь передавался `ctx` (= useSubsidyDetailCtx(),
// другая ссылка, чем `{ allSubsidies }` в SubsidiesView.vue) — makeCtxSingleton
// видел новый ctx и ПЕРЕСОБИРАЛ API с новым viewMode/effectiveView, не связанным
// с тем effectiveView, который SubsidiesView.vue уже держит в v-if для
// переключения таблица/карточки. Клик по переключателю менял viewMode второй,
// «осиротевшей» копии — экран не реагировал до полной перезагрузки (F5), когда
// SubsidiesView.vue пересобирала singleton заново и читала последнее значение
// из localStorage. Владелец, 29.09.
const { selectedYear, availableYears, mobile, viewMode, getSubsidyExportColumns, getSubsidyExportRows } = useSubsidyList()

const toast = useToast()
function showSnack(text: string, color: ToastType = 'success') {
  toast.addToast(text, color)
}

const authStore = useAuthStore()
const canEditFeo = computed(() => authStore.hasAction(ACTIONS.FEO_CATEGORY_EDIT!))
const router = useRouter()
function goToForecast() {
  const sid = ctx.selectedId.value
  router.push(sid ? { path: '/forecasts', query: { subsidy_id: String(sid) } } : { path: '/forecasts', query: { create: '1' } })
}

const exportingCumulative = ref(false)
async function downloadCumulativeExcel() {
  const sub = ctx.selectedSubsidy.value
  if (!sub) return
  exportingCumulative.value = true
  try {
    await exportSubsidyCumulativeXlsx(sub.id, `Нарастающие_${sub.name}_${sub.year}`)
  } catch (e: any) {
    showSnack(e?.detail || e?.message || 'Не удалось выгрузить нарастающие показатели', 'error')
  } finally {
    exportingCumulative.value = false
  }
}
</script>
