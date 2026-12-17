<template>
  <div class="subsidies-page">

    <!-- ── Header ── -->
    <SubsidyListHeader v-model:add-open="showAddDialog" :registry-area="registryArea" />

    <!-- ── Loading ── -->
    <!-- data-testid — E2E-маркер полноэкранного индикатора (Playwright,
         e2e/34-subsidy-noflicker.spec.ts): владелец требует, чтобы удаление и
         создание субсидии НЕ показывали этот блок (loadAll() с ним больше не
         вызывается на этих операциях, см. silentRefreshSubsidies() в скрипте). -->
    <div v-if="loading" class="d-flex justify-center py-16" data-testid="subsidies-loading">
      <v-progress-circular indeterminate color="primary" size="52" />
    </div>

    <template v-else>
      <!-- ── Empty ── -->
      <div v-if="filteredSubsidies.length === 0" class="empty-state">
        <v-icon icon="mdi-cash-off" size="64" color="grey-lighten-2" />
        <div class="text-h6 text-medium-emphasis mt-3">Нет субсидий за {{ selectedYear }} год</div>
        <v-btn class="mt-4" variant="tonal" color="primary" prepend-icon="mdi-plus" @click="showAddDialog = true">
          Добавить субсидию
        </v-btn>
      </div>

      <template v-else>
       <div ref="registryArea">
        <SubsidyListTable v-if="effectiveView === 'table'" />
        <SubsidyCardsGrid v-else />
       </div>

        <!-- ── Summary bar ── -->
        <SubsidySummaryBar />

        <!-- ── Detail panel ── -->
        <div v-if="selectedSubsidy" ref="detailPanelRef" class="detail-panel">
          <div class="detail-header">
            <v-icon icon="mdi-folder-open-outline" size="20" color="#3B82F6" class="mr-2" />
            <span class="detail-title">{{ selectedSubsidy.name }} — направления ФЭО</span>
            <v-chip v-if="selectedSubsidy.status === 'draft'" size="x-small" color="warning" variant="flat" class="ml-2">Черновик</v-chip>
            <v-btn
              v-if="canApproveSubsidy(selectedSubsidy)"
              size="small" variant="tonal" color="success" prepend-icon="mdi-check-decagram"
              class="ml-3"
              :loading="approvingSubsidyId === selectedSubsidy.id"
              @click="approveSubsidy(selectedSubsidy)"
            >Утвердить</v-btn>
            <v-btn
              size="small" variant="tonal" color="indigo" prepend-icon="mdi-chart-timeline-variant"
              class="ml-3"
              @click="router.push({ path: '/forecasts', query: { subsidy_id: String(selectedSubsidy.id) } })"
            >Сделать прогноз</v-btn>
            <v-btn
              size="small" variant="outlined" color="teal" prepend-icon="mdi-microsoft-excel"
              class="ml-2"
              :loading="exportingCumulative"
              title="Выгрузка нарастающих показателей по субсидии в Excel"
              @click="handleExportCumulative(selectedSubsidy)"
            >Нарастающие (Excel)</v-btn>
            <v-btn icon="mdi-close" size="x-small" variant="text" class="ml-auto" @click="selectedId = null" />
          </div>

          <!-- Волна 3C, п.12: плашка «есть корректировки на проверке» — видна
               только тому, у кого can_approve (право «Утверждать субсидию»);
               source — тот же /subsidy-revisions/context, что и RevisionDraftBar
               (Правило №6, второй запрос не заводим). -->
          <div v-if="subsidyRevision?.state.context?.pending_review?.length" class="rev-pending-banner">
            <v-icon icon="mdi-file-document-alert-outline" size="16" color="#7c3aed" class="mr-1" />
            <span v-for="pr in subsidyRevision.state.context.pending_review" :key="pr.id" class="rev-pending-item">
              Корректировка №{{ pr.number }} от {{ pr.author_name }} ждёт проверки
              <v-btn size="x-small" variant="tonal" color="deep-purple" class="ml-1"
                @click="router.push(`/subsidies/${selectedId}/revisions/${pr.id}`)"
              >Открыть</v-btn>
            </span>
          </div>

          <!-- Запросы «подтвердите перевод в Оплачено» по найденным в выписке
               платежам (задание владельца 04.10.2026) — ничего не рендерит,
               если pending-запросов нет. -->
          <PaidConfirmationsPanel :subsidy-id="selectedId" />

          <!-- Сверка «выписка ↔ закупки» по субсидии (задание 05.10.2026):
               красный баннер при расхождении, зелёная строка если сходится. -->
          <SubsidyPaymentControlBanner :subsidy-id="selectedId" />

          <!-- KPI mini-cards for selected subsidy -->
          <SubsidyKpiCards />

          <!-- FEO categories -->
          <div v-if="loadingFeo" class="d-flex justify-center py-8">
            <v-progress-circular indeterminate color="primary" />
          </div>

          <div v-else>
            <FeoTreeToolbar />

            <!-- «По категориям — вся субсидия» (владелец, 28.10.2026) заменяет
                 дерево ФЭО панелью SubsidyCategoryPanel.vue — см. её докстринг
                 и переключатель «Позиции» в FeoTreeToolbar.vue. -->
            <SubsidyCategoryPanel v-if="feoTreePrefs.feoItemsGroupBy.value === 'category_subsidy'" :subsidy-id="selectedId" />
            <SubsidyPurchasesPanel v-else-if="feoTreePrefs.feoItemsGroupBy.value === 'by_purchases'" :subsidy-id="selectedId" />
            <FeoTreeTable v-else />

            <!-- Волна 3B: плашка корректировки — только когда субсидия сейчас
                 правится через проверку (RevisionDraftBar сама прячется при
                 mode !== 'revision'). -->
            <RevisionDraftBar v-if="subsidyRevision" :revision="subsidyRevision" :overlay="revisionOverlay" />
          </div>

          <!-- Мероприятия + Журнал загрузок ФЭО (владелец, 19.10.2026) —
               раньше два отдельных блока, занимавших много места и видных
               всегда; теперь одна тонкая строка, каждая половина
               раскрывается по клику (SubsidyBottomSections.vue). reload()
               пробрасывается насквозь к SubsidyEventsPanel.vue — второй
               способ перезагрузки мероприятий не заводим (Правило №6). -->
          <SubsidyBottomSections ref="eventsPanelRef" :subsidy-id="selectedId" />
        </div>

      </template>
    </template>

    <SubsidyEditDialog ref="subsidyEditDialogRef" v-model:add-open="showAddDialog" v-model:edit-open="showEditDialog" />
    <SubsidyDeleteDialog ref="subsidyDeleteDialogRef" v-model="showDeleteDialog" @deleted="onSubsidyDeleted" />
    <SubsidySandboxDialog ref="subsidySandboxDialogRef" @changed="silentRefreshSubsidies" />
    <SubsidyTransferPurchasesDialog ref="transferPurchasesDialogRef" />
    <FeoCategoryDialog ref="feoCategoryDialogRef" v-model:add-open="showAddFeoDialog" v-model:edit-open="showEditFeoDialog" />
    <FeoCategoryDeleteDialog ref="feoCategoryDeleteDialogRef" v-model="showDeleteFeoDialog" />

    <AlignBudgetDialog ref="alignBudgetDialogRef" />
    <ExcessRejectDialog ref="excessRejectDialogRef" />
    <ReqItemEditDialog ref="reqItemEditDialogRef" />
    <ReqItemDeleteDialog ref="reqItemDeleteDialogRef" />
    <WishBlockedDeleteDialog ref="wishBlockedDeleteDialogRef" />
    <WishItemFeoEditDialog ref="wishItemFeoEditDialogRef" />

    <SubsidyApproversDialog />
    <SubsidyMembersDialog ref="subsidyMembersDialogRef" />
    <SubsidyCopyApproversDialog />
    <SubsidyApproverFormDialog />
    <SubsidyTemplatesDialog />
    <SubsidyCopyTemplatesDialog />
    <SubsidyContractorOverrideDialog ref="contractorOverrideDialogRef" />

    <FeoImportWizard />

    <PlannedItemEditDialog />
    <CategoryPlanEditDialog />
    <PlannedItemMapDialog />
    <PlannedItemAddDialog />

    <BudgetHistoryDialog ref="historyDialogRef" />

    <PlanGraphVersionHistoryDialog />
    <PlanGraphExportVersionsDialog />
    <PlanGraphSnapshotDialog />
    <PlanGraphSaveVersionDialog />

    <ProductPhotoPreviewDialog />
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted, onUnmounted, watch, nextTick } from 'vue'
import { useRouter, useRoute } from 'vue-router'
import { apiFetch } from '@/api'
import { exportSubsidyCumulativeXlsx } from '@/api/forecasts'
import { useGlobalSubsidy } from '@/composables/useGlobalSubsidy'
import { useLatestRequest } from '@/composables/useLatestRequest'
import { useResizableColumns } from '@/composables/useResizableColumns'
import { useToast, type ToastType } from '@/composables/useToast'
import { useAuthStore } from '@/stores/auth'
import '@/styles/subsidies.css'
import BudgetHistoryDialog from '@/components/BudgetHistoryDialog.vue'
import SubsidyListHeader from '@/components/subsidies/SubsidyListHeader.vue'
import SubsidyListTable from '@/components/subsidies/SubsidyListTable.vue'
import SubsidyCardsGrid from '@/components/subsidies/SubsidyCardsGrid.vue'
import SubsidySummaryBar from '@/components/subsidies/SubsidySummaryBar.vue'
import SubsidyKpiCards from '@/components/subsidies/SubsidyKpiCards.vue'
import PaidConfirmationsPanel from '@/components/subsidies/PaidConfirmationsPanel.vue'
import SubsidyPaymentControlBanner from '@/components/subsidies/SubsidyPaymentControlBanner.vue'
import FeoTreeToolbar from '@/components/subsidies/FeoTreeToolbar.vue'
import FeoTreeTable from '@/components/subsidies/FeoTreeTable.vue'
import SubsidyCategoryPanel from '@/components/subsidies/SubsidyCategoryPanel.vue'
import SubsidyPurchasesPanel from '@/components/subsidies/SubsidyPurchasesPanel.vue'
import { useSubsidyList } from '@/composables/subsidies/useSubsidyList'
import { useKpiDrilldown } from '@/composables/subsidies/useKpiDrilldown'
import { pickSubsidyMoneyFields } from '@/composables/subsidies/subsidyMoneyFields'
import SubsidyBottomSections from '@/components/subsidies/SubsidyBottomSections.vue'
import SubsidyEditDialog from '@/components/subsidies/SubsidyEditDialog.vue'
import SubsidyDeleteDialog from '@/components/subsidies/SubsidyDeleteDialog.vue'
import SubsidySandboxDialog from '@/components/subsidies/SubsidySandboxDialog.vue'
import SubsidyTransferPurchasesDialog from '@/components/subsidies/SubsidyTransferPurchasesDialog.vue'
import FeoCategoryDialog from '@/components/subsidies/FeoCategoryDialog.vue'
import FeoCategoryDeleteDialog from '@/components/subsidies/FeoCategoryDeleteDialog.vue'
import SubsidyApproversDialog from '@/components/subsidies/SubsidyApproversDialog.vue'
import SubsidyApproverFormDialog from '@/components/subsidies/SubsidyApproverFormDialog.vue'
import SubsidyCopyApproversDialog from '@/components/subsidies/SubsidyCopyApproversDialog.vue'
import SubsidyMembersDialog from '@/components/subsidies/SubsidyMembersDialog.vue'
import SubsidyTemplatesDialog from '@/components/subsidies/SubsidyTemplatesDialog.vue'
import SubsidyCopyTemplatesDialog from '@/components/subsidies/SubsidyCopyTemplatesDialog.vue'
import SubsidyContractorOverrideDialog from '@/components/subsidies/SubsidyContractorOverrideDialog.vue'
import ProductPhotoPreviewDialog from '@/components/subsidies/ProductPhotoPreviewDialog.vue'
import PlanGraphVersionHistoryDialog from '@/components/subsidies/PlanGraphVersionHistoryDialog.vue'
import PlanGraphExportVersionsDialog from '@/components/subsidies/PlanGraphExportVersionsDialog.vue'
import PlanGraphSnapshotDialog from '@/components/subsidies/PlanGraphSnapshotDialog.vue'
import PlanGraphSaveVersionDialog from '@/components/subsidies/PlanGraphSaveVersionDialog.vue'
import PlannedItemAddDialog from '@/components/subsidies/PlannedItemAddDialog.vue'
import PlannedItemEditDialog from '@/components/subsidies/PlannedItemEditDialog.vue'
import CategoryPlanEditDialog from '@/components/subsidies/CategoryPlanEditDialog.vue'
import PlannedItemMapDialog from '@/components/subsidies/PlannedItemMapDialog.vue'
import { usePlannedItems } from '@/composables/subsidies/usePlannedItems'
import FeoImportWizard from '@/components/subsidies/FeoImportWizard.vue'
import { provideSubsidyDetail } from '@/composables/subsidies/useSubsidyDetail'
import { useSubsidyTemplates } from '@/composables/subsidies/useSubsidyTemplates'
import AlignBudgetDialog from '@/components/subsidies/AlignBudgetDialog.vue'
import ExcessRejectDialog from '@/components/subsidies/ExcessRejectDialog.vue'
import ReqItemEditDialog from '@/components/subsidies/ReqItemEditDialog.vue'
import ReqItemDeleteDialog from '@/components/subsidies/ReqItemDeleteDialog.vue'
import WishBlockedDeleteDialog from '@/components/subsidies/WishBlockedDeleteDialog.vue'
import WishItemFeoEditDialog from '@/components/subsidies/WishItemFeoEditDialog.vue'
import { useFeoTreePrefs } from '@/composables/subsidies/useFeoTreePrefs'
import { useFeoTreeState } from '@/composables/subsidies/useFeoTreeState'
import { useFeoTreeAmounts } from '@/composables/subsidies/useFeoTreeAmounts'
import { useFeoTreeExcess } from '@/composables/subsidies/useFeoTreeExcess'
// «Где превышение» (владелец, 06.10.2026) — построен здесь с ctx, как и
// useFeoTreeExcess выше; FeoTreeRow.vue/SubsidyKpiCards.vue/ExcessDrilldownBar.vue
// переиспользуют singleton вызовом без аргумента.
import { useExcessDrilldown } from '@/composables/subsidies/useExcessDrilldown'
// «Законтрактовано/заказано/резерв» по статье ФЭО (владелец, 06.10.2026,
// PLAN.md .planning/quick/2026-10-06-feo-row-sums) — тот же приём singleton,
// грузится ТАМ ЖЕ и ТОГДА ЖЕ, что и plannedPurchaseTotals (loadFeoTree/
// refreshReqData ниже), FeoTreeRow.vue переиспользует без аргумента.
import { useFeoRowContractTotals } from '@/composables/subsidies/useFeoRowContractTotals'
import { useFeoTreeDnd } from '@/composables/subsidies/useFeoTreeDnd'
import { useFeoLevel5 } from '@/composables/subsidies/useFeoLevel5'
import { useSubsidyRevision } from '@/composables/subsidies/useSubsidyRevision'
import { provideRevisionOverlay } from '@/composables/subsidies/useRevisionOverlay'
import RevisionDraftBar from '@/components/subsidies/RevisionDraftBar.vue'
import { useFeoUndoStack, handleFeoUndoKeydown } from '@/composables/subsidies/useFeoUndoStack'
import { useSubsidiesPageCache } from '@/composables/useSubsidiesPageCache'
import { useFundingSources } from '@/composables/subsidies/useFundingSources'
import { useFeoReqItems } from '@/composables/subsidies/useFeoReqItems'
import { useFeoTreeSearch } from '@/composables/subsidies/useFeoTreeSearch'
import { captureScroll } from '@/composables/subsidies/usePreserveScroll'
// Раздел C (план ancient-prancing-music.md, 21.09) — общий с дашбордом
// переключатель «целиком/товары-услуги» (SubsidyKpiCards.vue); используется
// здесь только чтобы решить, догружать ли ?type_split=true к /dashboard/charts
// (Правило №6 — второго переключателя не заводим).
import { useKpiPrefs } from '@/composables/useKpiPrefs'
import { useKpiRecalc } from '@/composables/useKpiRecalc'
// Относительный путь (не '@/...'), т.к. tsconfig.app.json не содержит paths-маппинга
// для алиаса '@' (Vite резолвит его сам через vite.config.ts, но чистый tsc/vue-tsc —
// нет) — см. комментарий у остальных импортов типов в этом файле (не менялся волной 5c).
import type { SubsidyRow, FeoCategory, FeoNode, FeoActualItem, FeoReqItem, FeoReqRow, FeoPurchaseFolder } from '../composables/subsidies/types'

const { globalSubsidyId } = useGlobalSubsidy()

// Единственный экземпляр колонок дерева ФЭО ('feo-table') — useResizableColumns()
// НЕ singleton, поэтому создаётся здесь ОДИН раз и прокидывается в FeoTreeTable.vue/
// FeoLevel5Panel.vue через ctx.feoResize (см. их докстринги и useSubsidyDetail.ts).
const feoResize = useResizableColumns('feo-table', {
  name: 0, budget: 180, qty: 0, planned: 0, spent: 180, residual: 0, paid: 150,
})

const router = useRouter()
const route  = useRoute()

// ── State ─────────────────────────────────────────
const registryArea = ref<HTMLElement | null>(null)
const feoTableArea = ref<HTMLElement | null>(null)
const loading    = ref(false)
const loadingFeo = ref(false)

const allSubsidies = ref<SubsidyRow[]>([])
// Волна 2, п.5 (жалоба владельца: «после внесения каждого изменения меня
// бросает к самому верху страницы... моргание»). loadFeo() зовётся и при
// первом открытии субсидии, И после каждой мелкой правки (добавить плановую
// позицию, приравнять ФЭО к плану, добавить/удалить категорию — см. вызовы
// ctx.loadFeo(...) из FeoCategoryDialog.vue/FeoCategoryDeleteDialog.vue/
// AlignBudgetDialog.vue/useFeoPlannedItemAddDialog.ts и др., ниже по файлу
// сам loadFeo). Раньше loadingFeo=true на КАЖДЫЙ такой вызов — а
// `v-if="loadingFeo"`/`v-else` в шаблоне (см. блок «FEO categories» выше)
// на каждый такой toggle полностью РАЗМОНТИРУЕТ FeoTreeTable/FeoTreeToolbar
// и создаёт заново — это и есть прыжок наверх и моргание, а не только
// обнуление данных. Держим id субсидии, для которой дерево уже показано:
// повторная загрузка ТОЙ ЖЕ субсидии (правка) — «тихая» (без спиннера, без
// размонтирования), смена субсидии — как раньше (спиннер, ожидаемый переход
// в другой контекст).
let feoLoadedForSubsidyId: number | null = null

const showAddDialog      = ref(false)
const showEditDialog     = ref(false)
const showDeleteDialog   = ref(false)
const showAddFeoDialog   = ref(false)
const showEditFeoDialog  = ref(false)
const showDeleteFeoDialog = ref(false)

const historyDialogRef = ref<InstanceType<typeof BudgetHistoryDialog> | null>(null)
const approvingSubsidyId = ref<number | null>(null)
const selectedId      = ref<number | null>(null)

const { selectedYear, filteredSubsidies, effectiveView, mobile } = useSubsidyList({ allSubsidies })

const selectedSubsidy = computed(() =>
  allSubsidies.value.find(s => s.id === selectedId.value) ?? null
)

// 12-04: Residuals state
const feoResiduals = ref<Record<number, {
  feo_item_id: number
  name: string
  category_id: number
  planned_amount: number
  used_amount: number
  wish_used_amount: number
  residual: number
  linked_purchase_ids: number[]
}>>({})
const residualsLoading = ref(false)

// B5 (2026-09-01): право на запись в дерево категорий ФЭО.
const authStore = useAuthStore()

// ── Волна 3B: «Корректировка утверждённой субсидии через проверку» ──────────
// Module-singleton по subsidy_id (useSubsidyRevision.ts) — грузим /context при
// каждой смене выбранной субсидии, тем же watch'ом, что уже триггерит loadFeo
// (см. ниже по файлу). subsidyRevision — computed-обёртка (не сам singleton
// напрямую), чтобы шаблон/дочерние компоненты реагировали на смену selectedId.
const subsidyRevision = computed(() => (selectedId.value ? useSubsidyRevision(selectedId.value) : null))
watch(selectedId, (id) => { if (id) void useSubsidyRevision(id).loadContext() }, { immediate: true })

// Оверлей «было/станет» (useRevisionOverlay.ts) — provide здесь один раз,
// FeoTreeTable.vue/FeoTreeRow.vue читают его через inject (useRevisionOverlay()).
const revisionOverlay = provideRevisionOverlay(
  () => subsidyRevision.value?.state.context?.draft?.id ?? null,
  () => subsidyRevision.value?.state.detail?.ops ?? [],
  computed(() => subsidyRevision.value?.state.opsVersion ?? 0),
)

// canEditFeo — ЕДИНЫЙ гейт на запись в дерево ФЭО (Правило №6, не заводим
// второй флаг «можно ли корректировать» рядом): true и для прямого
// редактора (feo_category.edit), и для обладателя subsidy.correct, пока режим
// субсидии 'revision' — дальше feoWriteAdapter.ts сам решит, идёт правка в БД
// напрямую или в черновик корректировки. mode:'forbidden' (ни одного из двух
// прав, см. /subsidy-revisions/context) — поля остаются только для чтения.
const canEditFeo = computed(() => {
  if (authStore.hasAction('feo_category.edit')) return true
  return subsidyRevision.value?.state.context?.mode === 'revision'
})
// SaaS-роли и id пользователя для согласования превышения — см. useFeoTreeExcess.ts.

const toast = useToast()
function showSnack(
  text: string,
  color: ToastType = 'success',
  opts?: { actionText?: string; onAction?: () => void; duration?: number },
) {
  toast.addToast(text, color, opts)
}

const exportingCumulative = ref(false)
async function handleExportCumulative(sub: { id: number; name: string; year: number }) {
  exportingCumulative.value = true
  try {
    await exportSubsidyCumulativeXlsx(sub.id, `Нарастающие_${sub.name}_${sub.year}`)
  } catch (e: any) {
    showSnack(e?.detail || e?.message || 'Не удалось выгрузить нарастающие показатели', 'error')
  } finally {
    exportingCumulative.value = false
  }
}

const kpiPrefs = useKpiPrefs()
// Индикатор «карточки пересчитываются» (владелец, 23.10.2026, доп. задача
// к payroll_view) — общий singleton с SubsidyKpiCards.vue/KpiPayrollViewToggle.vue
// (Правило №6, useKpiRecalc.ts). silentRefreshSubsidies() сама по себе
// вызывается и из других мест (удаление/создание субсидии) — там флаг НЕ
// включается (владелец просил индикатор именно на смену ФОТ/типа-разбивки,
// не на обычное фоновое обновление списка), поэтому recalc стартуется в
// самих watch() ниже, а не внутри функции.
const kpiRecalc = useKpiRecalc()

// ── Дерево ФЭО: composables (волна 5c) ─────────────────────────────────────
// Порядок вызовов важен только для того, что нужно СРАЗУ (refs/computed) —
// функции-оркестраторы ниже (loadFeo/refreshReqData/openXxx-трамполины)
// объявлены через `function` (hoisting) и могут ссылаться на любые из этих
// composables независимо от текстового порядка.
const feoTreePrefs = useFeoTreePrefs()
const feoTreeState = useFeoTreeState({ expandedIds: feoTreePrefs.expandedIds })
const feoTreeAmounts = useFeoTreeAmounts({
  purchaseTotals: feoTreeState.purchaseTotals,
  plannedPurchaseTotals: feoTreeState.plannedPurchaseTotals,
  plannedPurchaseQty: feoTreeState.plannedPurchaseQty,
  plannedPurchaseTotalsLinked: feoTreeState.plannedPurchaseTotalsLinked,
  plannedPurchaseQtyLinked: feoTreeState.plannedPurchaseQtyLinked,
  plannedPurchaseTotalsOver: feoTreeState.plannedPurchaseTotalsOver,
  plannedPurchaseQtyOver: feoTreeState.plannedPurchaseQtyOver,
  plannedPurchaseForecast: feoTreeState.plannedPurchaseForecast,
  planTreeByCat: feoTreeState.planTreeByCat,
  plannedItemsByCat: feoTreeState.plannedItemsByCat,
  feoTree: feoTreeState.feoTree,
  plannedBase: feoTreePrefs.plannedBase,
  selectedSubsidy, allSubsidies, selectedId,
  // silentRefreshSubsidies — function-декларация ниже в этом же <script setup>
  // (hoisting): к моменту, когда syncFeoFilled реально её вызовет, объявление
  // уже исполнено. Единственный канал, которым карточка субсидии после правки
  // дерева ФЭО узнаёт серверный calculated_budget (Правило №6, см. докстринг
  // syncFeoFilled в useFeoTreeAmounts.ts).
  silentRefreshSubsidies,
})
const feoTreeExcess = useFeoTreeExcess({
  planTreeByCat: feoTreeState.planTreeByCat,
  planExcessApprovals: feoTreeState.planExcessApprovals,
  selectedId,
  refreshReqData,
})
// «Где превышение» (владелец, 06.10.2026) — построен здесь с ctx (singleton,
// как feoTreeExcess выше); дочерние компоненты (FeoTreeRow.vue/
// SubsidyKpiCards.vue/ExcessDrilldownBar.vue) переиспользуют вызовом без
// аргумента, SubsidiesView.vue сам этот API не читает — поэтому не
// присваивается переменной (noUnusedLocals).
useExcessDrilldown({
  feoCategories: feoTreeState.feoCategories,
  planTreeByCat: feoTreeState.planTreeByCat,
  expandedIds: feoTreePrefs.expandedIds,
  feoTableArea,
  selectedId,
})
// «Законтрактовано/заказано/резерв» (см. докстринг импорта выше) — тот же
// singleton-приём, FeoTreeRow.vue переиспользует вызовом без аргумента.
const feoRowContractTotals = useFeoRowContractTotals({
  feoTree: feoTreeState.feoTree,
  selectedId,
})
const feoLevel5 = useFeoLevel5({
  selectedId,
  feoCategories: feoTreeState.feoCategories,
  feoTree: feoTreeState.feoTree,
  flattenAll: feoTreeState.flattenAll,
  expandedItemPanels: feoTreePrefs.expandedItemPanels,
  expandedPlannedItems: feoTreePrefs.expandedPlannedItems,
  collapsedPlannedItems: feoTreePrefs.collapsedPlannedItems,
  feoResidualNoteFor: feoTreeAmounts.feoResidualNoteFor,
  refreshReqData,
  feoTableArea,
})
// matchedReqQty/matchedReqTotal нужны feoTreeAmounts (feoQtyDisplayFor/feoPlannedDisplayFor/
// mergedQtyDiff), но сами живут в useFeoReqItems.ts, которому в свою очередь нужны
// isManualPosLeaf/hasOwnPlannedAmountFor из feoTreeAmounts — цикл модулей разорван
// косвенной провязкой (см. докстринг setMatchedReqFns в useFeoTreeAmounts.ts).
const feoReqItems = useFeoReqItems({
  router,
  feoTree: feoTreeState.feoTree,
  flattenAll: feoTreeState.flattenAll,
  visibleFeoNodes: feoTreeState.visibleFeoNodes,
  isNodeVisible: feoTreeState.isNodeVisible,
  plannedItemsByCat: feoTreeState.plannedItemsByCat,
  plannedBase: feoTreePrefs.plannedBase,
  feoItemsGroupBy: feoTreePrefs.feoItemsGroupBy,
  expandedIds: feoTreePrefs.expandedIds,
  expandedReqItems: feoTreePrefs.expandedReqItems,
  comparisonData: feoLevel5.comparisonData,
  ensureComparison: feoLevel5.ensureComparison,
  openReqItemEdit,
  confirmReqItemDelete,
  openMapDialog: (a: FeoActualItem, catId: number) => plannedItems.openMapDialog(a, catId),
})
feoTreeAmounts.setMatchedReqFns(feoReqItems.matchedReqQty, feoReqItems.matchedReqTotal)
const feoTreeDnd = useFeoTreeDnd({
  feoCategories: feoTreeState.feoCategories,
  visibleFeoNodes: feoTreeState.visibleFeoNodes,
  selectedId,
  loadFeo,
  syncFeoFilled: feoTreeAmounts.syncFeoFilled,
})
// Поиск по субсидии в дереве ФЭО (владелец, 2026-09-15) — см. докстринг файла.
const feoTreeSearch = useFeoTreeSearch({
  selectedId,
  feoCategories: feoTreeState.feoCategories,
  expandedIds: feoTreePrefs.expandedIds,
  expandedItemPanels: feoTreePrefs.expandedItemPanels,
  comparisonData: feoLevel5.comparisonData,
  loadingComparison: feoLevel5.loadingComparison,
  refreshComparison: feoLevel5.refreshComparison,
  feoTableArea,
})

// Стек отмены/повтора дерева плана (владелец, п.4 волны 4, 2026-09-13) — стек
// живёт в рамках ОДНОЙ субсидии, поэтому получает selectedId и сам обнуляется
// при её смене (см. watch внутри useFeoUndoStack.ts).
const feoUndo = useFeoUndoStack({ selectedId })

// ── Плановые позиции (usePlannedItems.ts, тот же singleton-паттерн) ────────
const plannedItems = usePlannedItems({
  selectedId,
  feoCategories: feoTreeState.feoCategories,
  loadFeo,
  comparisonData: feoLevel5.comparisonData,
  refreshComparison: feoLevel5.refreshComparison,
  ensureComparison: feoLevel5.ensureComparison,
  refreshReqData,
  factForPlanned: feoLevel5.factForPlanned,
  feoTableArea,
})

// ── Диалоги дерева ФЭО (волна 5c): рефы + трамполины ────────────────────────
const alignBudgetDialogRef = ref<InstanceType<typeof AlignBudgetDialog> | null>(null)
const excessRejectDialogRef = ref<InstanceType<typeof ExcessRejectDialog> | null>(null)
const reqItemEditDialogRef = ref<InstanceType<typeof ReqItemEditDialog> | null>(null)
const reqItemDeleteDialogRef = ref<InstanceType<typeof ReqItemDeleteDialog> | null>(null)
const wishBlockedDeleteDialogRef = ref<InstanceType<typeof WishBlockedDeleteDialog> | null>(null)
const wishItemFeoEditDialogRef = ref<InstanceType<typeof WishItemFeoEditDialog> | null>(null)

function openAlignBudgetConfirm(node: FeoNode) {
  alignBudgetDialogRef.value?.open(node)
}
function openExcessRejectDialog(node: FeoNode) {
  excessRejectDialogRef.value?.open(node)
}
function openReqItemEdit(node: FeoNode, item: FeoReqItem) {
  reqItemEditDialogRef.value?.open(node, item)
}
function openReqItemEditFromActual(node: FeoNode, actual: FeoActualItem) {
  reqItemEditDialogRef.value?.openFromActual(node, actual)
}
// Позиция «из заявки»: пока закупка в скрытом статусе 'wishes', точечно удалить её нельзя — редактируют в заявке.
function confirmReqItemDelete(node: FeoNode, item: FeoReqItem) {
  if (item.wish_id && item.purchase_status === 'wishes') {
    wishBlockedDeleteDialogRef.value?.open(item.wish_id, node.id, item.item_name, item.quantity, item.unit, item.total_price)
    return
  }
  reqItemDeleteDialogRef.value?.open(node.id, item.purchase_id, item.id, item.item_name)
}
function openWishItemFeoEdit(node: FeoNode, item: FeoReqItem) {
  wishItemFeoEditDialogRef.value?.open(node, item)
}

// Подсветка строк дерева при клике по KPI-плитке (useKpiDrilldown.ts) — остаются здесь
// (а не в useFeoReqItems.ts): им нужен `kpi`, а `kpi` сам собирается из mergedReqByCat/
// purchaseFoldersByCat (feoReqItems) — цикл разорван тем, что kpi создаётся ПОСЛЕ
// feoReqItems, а эти три маленькие функции — после kpi (см. их вызов в шаблоне через ctx).
function kpiReqRowClass(row: FeoReqRow): string {
  if (!kpi.activeKpi.value) return ''
  const hit = row.items.some(it => kpi.kpiItemIds.value.has(it.id))
  if (!hit) return 'feo-kpi-dim'
  return row.group ? 'feo-kpi-hl' : 'feo-kpi-path'
}
function kpiItemRowClass(it: FeoReqItem | FeoActualItem): string {
  if (!kpi.activeKpi.value) return ''
  const id = 'id' in it ? it.id : it.purchase_item_id
  return kpi.kpiItemIds.value.has(id) ? 'feo-kpi-hl' : 'feo-kpi-dim'
}
function kpiFolderClass(f: FeoPurchaseFolder): string {
  if (!kpi.activeKpi.value) return ''
  return f.items.some(it => kpi.kpiItemIds.value.has(it.id)) ? 'feo-kpi-path' : 'feo-kpi-dim'
}

// ── Data load (оркестрация — остаётся в view, см. её докстринг) ────────────
async function loadAll() {
  loading.value = true
  try {
    // Раздел B/C (21.09): ?type_split=true — лениво, только когда переключатель
    // уже стоит на «Товары и услуги» (persisted localStorage) — обычная загрузка
    // не утяжеляется (Правило №6, тот же флаг, что и useDashboardData.ts).
    const typeSplitQs = kpiPrefs.kpiTypeSplit.value === 'split' ? '&type_split=true' : ''
    // payroll_view (владелец, план payroll_view, 23.10.2026) — 'exclude'
    // просит бэкенд уже вычистить ФОТ (тот же scrub_payroll_from_dashboard_
    // charts, что и для пользователя без права, ПРАВИЛО №6), 'only' форсирует
    // разбивку по видам (budget_payroll/planned_payroll/widget[stage][`_payroll`]),
    // которую SubsidyKpiCards.vue::rawSplitFor уже умеет читать.
    const payrollQs = kpiPrefs.payrollView.value !== 'all' ? `&payroll_view=${kpiPrefs.payrollView.value}` : ''
    const charts = await apiFetch<any>(`/dashboard/charts?scope=managed${typeSplitQs}${payrollQs}`)
    kpiPrefs.payrollVisible.value = charts.payroll_visible ?? false
    allSubsidies.value = charts.subsidy_stats.map((s: any) => ({
      id: s.id, name: s.name, year: s.year, budget: s.budget,
      // «Копия субсидии для экспериментов» (план breezy-mixing-lovelace.md,
      // Часть Б, правка после приёмки): без этого поля карточка/строка копии
      // не отличает себя от обычной субсидии — показывала «Скопировать для
      // эксперимента» вместо «Удалить копию»/«Сделать настоящей».
      is_sandbox: s.is_sandbox ?? false,
      copied_from_id: s.copied_from_id ?? null,
      calculated_budget: s.calculated_budget ?? 0,
      // Дефект (прод, «ХО (копия)», 05.10.2026): paid = total_paid (status='paid'
      // only) показывал 0 для закупок, оплаченных по отметке/выпиской, но ещё не
      // переведённых в статус 'paid'. paid_declared — тот же источник, что уже
      // показывает SubsidyKpiCards.vue (ПРАВИЛО №6, backend/app/services/
      // subsidy_paid_breakdown.py) — «оплачено по отметке сотрудников».
      planned: s.planned_tree ?? s.total_planned, paid: s.paid_declared ?? s.total_paid, contracted: s.total_confirmed,
      // Баг 05.10.2026 (найден при этом фиксе): SubsidyKpiCards.vue уже читал
      // .paid_declared/.paid_confirmed напрямую, но это поле никогда не
      // попадало сюда из API-ответа — карточка молча показывала 0 для обоих
      // чисел дуали. paid выше = тот же paid_declared, под отдельным именем —
      // ОДИН источник (ПРАВИЛО №6), просто два потребителя читают по-разному.
      paid_declared: s.paid_declared ?? s.total_paid ?? 0,
      paid_confirmed: s.paid_confirmed ?? 0,
      paid_declared_by_kind: s.paid_declared_by_kind ?? null,
      paid_confirmed_by_kind: s.paid_confirmed_by_kind ?? null,
      plan_schedule: s.total_plan_schedule ?? 0,
      ordered: s.total_ordered ?? 0,
      feo_budget_total: s.feo_budget_total ?? 0,
      feo_filled: s.feo_filled ?? false,
      // Решение владельца 06.10.2026 — см. composables/subsidies/types.ts.
      budget_from_plan: s.budget_from_plan ?? false,
      contractor_id: s.contractor_id ?? null,
      contractor_name: s.contractor_name ?? null,
      contractor_inn: s.contractor_inn ?? null,
      remaining: s.remaining ?? null,
      planned_amount: s.planned_amount ?? null,
      budget_discrepancy: s.budget_discrepancy ?? null,
      // Квик-план 2026-10-02 (PLAN.md п.1, фикс приёмки) + фикс 06.10.2026:
      // карточки «Можно перераспределить»/«Экономия по закупкам» показывали
      // «—»/0 — поля приходят с /dashboard/charts (committed_amounts.py/
      // purchase_economy.py и т.д.), но раскладка их теряла. Единый источник
      // (Правило №6) — список полей в одной функции, не дублируем его здесь
      // и во втором месте этого файла (см. silentRefreshSubsidies() ниже).
      ...pickSubsidyMoneyFields(s),
      work: s.total_work ?? 0,
      contracts: s.total_contracts ?? 0,
      delivered: s.total_delivered ?? 0,
      delivered_unpaid: s.total_delivered_unpaid ?? 0,
      delivered_unpaid_declared_by_kind: s.delivered_unpaid_declared_by_kind ?? null,
      widget: s.widget ?? null,
      ceiling_warn_percent: s.ceiling_warn_percent ?? 90,
      ceiling_total: s.ceiling_total ?? 0,
      ceiling_committed_total: s.ceiling_committed_total ?? 0,
      ceiling_committed_percent: s.ceiling_committed_percent ?? 0,
      ceiling_near_warning: s.ceiling_near_warning ?? false,
      ceiling_exceeded: s.ceiling_exceeded ?? false,
      status: 'approved', // fallback, перезаписывается ниже реальным значением
    }))
    try {
      const statusRows = await apiFetch<Array<{ id: number; status?: string; ceiling_block_mode?: string; created_by?: number | null; approved_by?: number | null; approved_at?: string | null }>>('/subsidies/')
      const byId = new Map(statusRows.map(r => [r.id, r]))
      for (const row of allSubsidies.value) {
        const found = byId.get(row.id)
        if (found) {
          row.status = found.status ?? 'approved'
          row.ceiling_block_mode = found.ceiling_block_mode ?? 'culprits_only'
          row.created_by = found.created_by ?? null
          row.approved_by = found.approved_by ?? null
          row.approved_at = found.approved_at ?? null
        }
      }
    } catch (e) {
      console.warn('[subsidies] status load failed:', e)
    }
    const years = [...new Set(allSubsidies.value.map((s: SubsidyRow) => s.year))].sort((a, b) => b - a)
    if (years.length) selectedYear.value = years[0]!  // always reset to most recent year

    // Handle ?sid=X navigation from Quick Access
    const sidParam = route.query.sid
    if (sidParam) {
      const targetId = Number(sidParam)
      const target = allSubsidies.value.find(s => s.id === targetId)
      if (target) {
        selectedYear.value = target.year
        selectedId.value = targetId
        loadFeo(targetId)
      }
    }
  } catch (e) {
    showSnack('Ошибка загрузки данных', 'error')
  } finally {
    loading.value = false
  }
}

// Id, удалённые в ТЕКУЩЕЙ сессии — форс-игнорировать в silentRefreshSubsidies(),
// если фоновый /dashboard/charts стартовал ДО того, как DELETE долетел до
// сервера, и всё ещё содержит удалённую строку (та же гонка, что раньше
// чинилась в onSubsidyDeleted() через await loadAll() + filter, см. историю
// ниже — теперь чиним в самом источнике слияния, а не постфактум).
const recentlyDeletedIds = new Set<number>()

// Тихое обновление сводных чисел (владелец, 2026-09-16, дословно: «Удаление и
// добавление субсидий должно происходить без перезагрузки экрана и без его
// моргания»). В отличие от loadAll() НЕ выставляет loading (не размонтирует
// v-if/v-else блок таблицы/карточек) и не заменяет allSubsidies.value целиком —
// только точечно обновляет поля уже показанных объектов ПО ССЫЛКЕ (Object.assign
// в существующий элемент массива, не замена ссылки) и дописывает подтверждённо
// новые id. v-for по :key="s.id" в SubsidyCardsGrid.vue/SubsidyListTable.vue
// патчит DOM конкретной карточки/строки на месте, а не размонтирует всю сетку —
// соседние карточки остаются ТЕМИ ЖЕ DOM-узлами. Вызывается вместо ctx.loadAll()
// из SubsidyDeleteDialog.vue (через onSubsidyDeleted) и SubsidyEditDialog.vue
// (updateSubsidy) — оба места раньше звали await ctx.loadAll(), что on каждую
// мелкую правку включало `loading=true` и на миг размонтировало всю сетку.
// guardToken (владелец, 23.10.2026, доп.) — передают ТОЛЬКО вызовы из
// watch(kpiTypeSplit)/watch(payrollView) ниже (useKpiRecalc.ts, Правило №6):
// при быстром повторном переключении режима несколько таких вызовов могут
// лететь одновременно, и более медленный должен молча отбросить свой ответ,
// а не затереть карточки числами уже не актуального режима. Остальные
// вызыватели (удаление/создание субсидии) не передают токен — для них это
// обычное фоновое обновление без проверки устаревания, как и раньше.
async function silentRefreshSubsidies(guardToken?: number) {
  try {
    const typeSplitQs = kpiPrefs.kpiTypeSplit.value === 'split' ? '&type_split=true' : ''
    const payrollQs = kpiPrefs.payrollView.value !== 'all' ? `&payroll_view=${kpiPrefs.payrollView.value}` : ''
    const charts = await apiFetch<any>(`/dashboard/charts?scope=managed${typeSplitQs}${payrollQs}`)
    if (guardToken !== undefined && !kpiRecalc.isCurrent(guardToken)) return
    kpiPrefs.payrollVisible.value = charts.payroll_visible ?? false
    const rows: any[] = charts.subsidy_stats || []
    let statusRows: Array<{ id: number; status?: string; ceiling_block_mode?: string; created_by?: number | null; approved_by?: number | null; approved_at?: string | null }> = []
    try {
      statusRows = await apiFetch<typeof statusRows>('/subsidies/')
    } catch (e) {
      // Статус необязателен для этого тихого обновления — та же логика
      // деградации, что и в loadAll() (см. её catch ниже по файлу).
      console.warn('[subsidies] silent status refresh failed:', e)
    }
    const statusById = new Map(statusRows.map(r => [r.id, r]))
    const existingById = new Map(allSubsidies.value.map(s => [s.id, s]))
    for (const s of rows) {
      if (recentlyDeletedIds.has(s.id)) continue
      const mapped = {
        id: s.id, name: s.name, year: s.year, budget: s.budget,
        is_sandbox: s.is_sandbox ?? false,
        copied_from_id: s.copied_from_id ?? null,
        calculated_budget: s.calculated_budget ?? 0,
        // Тот же фикс, что и в loadAll() выше (ПРАВИЛО №6 — не вторая формула).
        planned: s.planned_tree ?? s.total_planned, paid: s.paid_declared ?? s.total_paid, contracted: s.total_confirmed,
        paid_declared: s.paid_declared ?? s.total_paid ?? 0,
        paid_confirmed: s.paid_confirmed ?? 0,
        paid_declared_by_kind: s.paid_declared_by_kind ?? null,
        paid_confirmed_by_kind: s.paid_confirmed_by_kind ?? null,
        plan_schedule: s.total_plan_schedule ?? 0,
        ordered: s.total_ordered ?? 0,
        feo_budget_total: s.feo_budget_total ?? 0,
        feo_filled: s.feo_filled ?? false,
        budget_from_plan: s.budget_from_plan ?? false,
        contractor_id: s.contractor_id ?? null,
        contractor_name: s.contractor_name ?? null,
        contractor_inn: s.contractor_inn ?? null,
        remaining: s.remaining ?? null,
        planned_amount: s.planned_amount ?? null,
        budget_discrepancy: s.budget_discrepancy ?? null,
        // Тот же единый источник, что и в loadAll() выше (ПРАВИЛО №6) —
        // не вторая копия списка полей.
        ...pickSubsidyMoneyFields(s),
        work: s.total_work ?? 0,
        contracts: s.total_contracts ?? 0,
        delivered: s.total_delivered ?? 0,
        delivered_unpaid: s.total_delivered_unpaid ?? 0,
        delivered_unpaid_declared_by_kind: s.delivered_unpaid_declared_by_kind ?? null,
        widget: s.widget ?? null,
        ceiling_warn_percent: s.ceiling_warn_percent ?? 90,
        ceiling_total: s.ceiling_total ?? 0,
        ceiling_committed_total: s.ceiling_committed_total ?? 0,
        ceiling_committed_percent: s.ceiling_committed_percent ?? 0,
        ceiling_near_warning: s.ceiling_near_warning ?? false,
        ceiling_exceeded: s.ceiling_exceeded ?? false,
      }
      const foundStatus = statusById.get(s.id)
      const statusFields = foundStatus
        ? { status: foundStatus.status ?? 'approved', ceiling_block_mode: foundStatus.ceiling_block_mode ?? 'culprits_only', created_by: foundStatus.created_by ?? null, approved_by: foundStatus.approved_by ?? null, approved_at: foundStatus.approved_at ?? null }
        : {}
      const existing = existingById.get(s.id)
      if (existing) {
        // Обновляем поля НА МЕСТЕ (тот же объект-элемент массива) — v-for не
        // видит замены ссылки и не перемонтирует DOM-узел карточки/строки.
        Object.assign(existing, mapped, statusFields)
      } else {
        // Подтверждённо новая субсидия на сервере, которой ещё нет локально
        // (создана в другой вкладке/сессии) — не теряем её, дописываем.
        allSubsidies.value.push({ ...mapped, status: 'approved', ...statusFields } as SubsidyRow)
      }
    }
  } catch (e: any) {
    // Молча оставляем локальное состояние как есть (без «воскрешения» и без
    // отката UI) — но сообщаем конкретную причину, не generic «Ошибка».
    console.warn('[subsidies] silent refresh failed:', e)
    showSnack(e?.detail || e?.payload?.message || 'Не удалось обновить сводные данные субсидий (список актуален, суммы могут отставать)', 'error')
  }
}

// Раздел C (21.09): владелец включает «Товары и услуги» ПОСЛЕ первой загрузки
// списка (обычный сценарий — pref не был persisted split при заходе на
// вкладку) — widget уже в allSubsidies.value, но БЕЗ *_goods/_services/
// _unspecified (загружен без ?type_split=true). Тихий refresh (без
// loading=true — не моргает сеткой) один раз догружает split-поля; повторный
// переключатель туда-обратно новых запросов не делает (проверка на уже
// присутствующее поле у текущей выбранной субсидии).
watch(() => kpiPrefs.kpiTypeSplit.value, (v) => {
  if (v !== 'split') return
  const s = selectedSubsidy.value ?? allSubsidies.value[0]
  const hasSplit = s?.widget && Object.values(s.widget).some(w => Object.keys(w).some(k => k.endsWith('_goods')))
  if (!hasSplit) {
    // Индикатор «пересчитываю…» (владелец, 23.10.2026, доп.) — токен
    // из useKpiRecalc.ts гасится после ответа (или отбрасывается, если за
    // это время стартовал более новый вызов), см. её docstring.
    const guardToken = kpiRecalc.startRecalc()
    silentRefreshSubsidies(guardToken).finally(() => kpiRecalc.finishRecalc(guardToken))
  }
})

// payroll_view (владелец, план payroll_view, 23.10.2026) — КАЖДАЯ смена
// обязана перезапросить /dashboard/charts (не ленивая догрузка, как
// kpiTypeSplit выше): бэкенд считает ПО-РАЗНОМУ, что отдавать, для каждого
// из трёх режимов (exclude вычищает числа, only форсирует разбивку по видам,
// см. dashboard_charts.py::effective_type_split) — старые данные одного
// режима не годятся для другого.
watch(() => kpiPrefs.payrollView.value, () => {
  // Та же защита от устаревшего ответа, что и у kpiTypeSplit выше.
  const guardToken = kpiRecalc.startRecalc()
  silentRefreshSubsidies(guardToken).finally(() => kpiRecalc.finishRecalc(guardToken))
})

async function downloadFeoTemplate(subsidyId?: number, subsidyName?: string) {
  const token = localStorage.getItem('auth_token')
  const qs = subsidyId ? `?subsidy_id=${subsidyId}` : ''
  const res = await fetch(`/api/feo-categories/unified-template${qs}`, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  })
  if (!res.ok) { showSnack('Ошибка загрузки шаблона', 'error'); return }
  const blob = await res.blob()
  const url = URL.createObjectURL(blob)
  const safeName = subsidyName ? subsidyName.replace(/[\\/:*?"<>|]/g, '_').trim() : ''
  const fname = safeName
    ? `Единый_шаблон_импорта_${safeName}.xlsx`
    : 'Единый_шаблон_импорта_GALA.xlsx'
  const a = document.createElement('a'); a.href = url; a.download = fname; a.click()
  URL.revokeObjectURL(url)
}

async function loadFeo(subsidyId: number) {
  // «Тихая» перезагрузка — та же субсидия, что уже показана (правка внутри
  // неё), а не переход к другой. Не трогаем loadingFeo (не размонтируем
  // v-if/v-else блок с деревом) и не обнуляем данные ДО ответа сервера —
  // ниже все refs заменяются ОДНИМ проходом уже готовыми данными, поэтому
  // v-for дерева патчит существующие DOM-узлы по :key вместо
  // удалить-всё-и-создать-заново. Приём как в useKpiDrilldown.ts
  // (applyKpiExpansion — одно присваивание на ref) — сохраняем позицию
  // скролла на всякий случай (nextTick ниже), не изобретаем новый механизм.
  const isRefresh = feoLoadedForSubsidyId === subsidyId
  const scrollEl = feoTableArea.value
  // Владелец говорит именно про «бросает к самому верху страницы» — помимо
  // внутренней прокрутки .feo-table-wrap, это ЕЩЁ и window.scrollY: пока
  // дерево было спрятано за спиннером (v-if=loadingFeo), высота документа
  // на миг схлопывалась, и браузер сам подрезал scrollY. Основной фикс выше
  // (не трогать loadingFeo/не обнулять данные на «тихой» перезагрузке) не
  // даёт высоте схлопнуться вовсе, restoreScroll (usePreserveScroll.ts,
  // Правило №6 — один общий механизм, его же используют удаление/правка/
  // добавление плановой позиции в useFeoLevel5.ts/useFeoPlannedItemEditDialog.ts/
  // useFeoPlannedItemAddDialog.ts) — подстраховка.
  const restoreScroll = isRefresh ? captureScroll(scrollEl) : null
  if (!isRefresh) {
    loadingFeo.value = true
    feoTreeState.feoCategories.value = []
    feoTreeState.purchaseTotals.value = {}
    feoTreeState.plannedPurchaseTotals.value = {}
    feoTreeState.plannedPurchaseQty.value = {}
    feoTreeState.plannedPurchaseTotalsLinked.value = {}
    feoTreeState.plannedPurchaseQtyLinked.value = {}
    feoTreeState.plannedPurchaseTotalsOver.value = {}
    feoTreeState.plannedPurchaseQtyOver.value = {}
    feoTreeState.plannedPurchaseForecast.value = {}
    feoTreeState.planTreeByCat.value = {}
    feoTreeState.planExcessApprovals.value = {}
    feoTreeState.unassignedFeo.value = { amount: 0, purchase_count: 0, purchase_ids: [] }
    feoTreeState.plannedItemsByCat.value = {}
    feoTreeState.plannedItemsLoaded.value = false
  }
  // expandedReqItems больше НЕ сбрасывается здесь безусловно — см. комментарий в
  // useFeoTreePrefs.ts (persist через FEO_DISPLAY_PREFS_KEY).
  try {
    const [cats, totals, plannedTotals, plannedItemsRes, planTree] = await Promise.all([
      apiFetch<FeoCategory[]>(`/feo-categories/?subsidy_id=${subsidyId}`),
      apiFetch<Record<number, number>>(`/feo-categories/purchase-totals?subsidy_id=${subsidyId}`),
      apiFetch<Record<number, { total: number; qty: number; total_linked?: number; qty_linked?: number; total_over?: number; qty_over?: number; forecast?: number; forecast_over?: number; plan_manual?: number }>>(`/feo-categories/planned-purchase-totals?subsidy_id=${subsidyId}`),
      apiFetch<Record<number, FeoReqItem[]>>(`/feo-categories/planned-purchase-items?subsidy_id=${subsidyId}`),
      apiFetch<Record<string, any>>(`/feo-categories/plan-tree?subsidy_id=${subsidyId}`),
    ])
    feoLoadedForSubsidyId = subsidyId
    feoTreeState.feoCategories.value = cats
    feoTreeState.purchaseTotals.value = totals
    feoTreeState.planTreeByCat.value = feoTreeState.splitPlanTree(planTree)
    feoTreeExcess.loadPlanExcessApprovals(subsidyId)
    feoTreeState.plannedItemsByCat.value = plannedItemsRes
    feoTreeState.plannedItemsLoaded.value = true
    // Не в Promise.all выше намеренно — параллельный исполнитель бэка мог ещё
    // не доделать эндпоинт (см. PLAN.md); loadRowContractTotals сама глотает
    // ошибку, и падение этого запроса не должно задерживать/ронять отрисовку
    // дерева.
    feoRowContractTotals.loadRowContractTotals(subsidyId)
    const sums: Record<number, number> = {}
    const qtys: Record<number, number> = {}
    const sumsLinked: Record<number, number> = {}
    const qtysLinked: Record<number, number> = {}
    const sumsOver: Record<number, number> = {}
    const qtysOver: Record<number, number> = {}
    const forecasts: Record<number, { forecast: number; forecast_over: number; plan_manual: number }> = {}
    for (const [k, v] of Object.entries(plannedTotals)) {
      const totalLinked = Number(v?.total_linked || 0)
      const qtyLinked = Number(v?.qty_linked || 0)
      const totalOver = Number(v?.total_over || 0)
      const qtyOver = Number(v?.qty_over || 0)
      sums[Number(k)] = Number(v?.total || 0) - totalLinked - totalOver
      qtys[Number(k)] = Number(v?.qty || 0) - qtyLinked - qtyOver
      sumsLinked[Number(k)] = totalLinked
      qtysLinked[Number(k)] = qtyLinked
      sumsOver[Number(k)] = totalOver
      qtysOver[Number(k)] = qtyOver
      forecasts[Number(k)] = {
        forecast: Number(v?.forecast || 0),
        forecast_over: Number(v?.forecast_over || 0),
        plan_manual: Number(v?.plan_manual || 0),
      }
    }
    feoTreeState.plannedPurchaseTotals.value = sums
    feoTreeState.plannedPurchaseQty.value = qtys
    feoTreeState.plannedPurchaseTotalsLinked.value = sumsLinked
    feoTreeState.plannedPurchaseQtyLinked.value = qtysLinked
    feoTreeState.plannedPurchaseTotalsOver.value = sumsOver
    feoTreeState.plannedPurchaseQtyOver.value = qtysOver
    feoTreeState.plannedPurchaseForecast.value = forecasts
    // Восстановленные из localStorage раскрытые панели «план vs факт» не тянут свои
    // данные сами — toggleItemPanel грузит их только по клику. Подгружаем явно.
    for (const id of feoTreePrefs.expandedItemPanels.value) {
      if (feoTreeState.feoCategories.value.some(c => c.id === id)) feoLevel5.refreshComparison(id)
    }
  } catch {
    showSnack('Ошибка загрузки категорий ФЭО', 'error')
  } finally {
    if (!isRefresh) loadingFeo.value = false
    // Подстраховка на случай, если замена данных всё же сдвинула высоту
    // контента (новая строка, изменившиеся суммы) — возвращаем скролл
    // контейнера туда, где он был до правки (жалоба владельца: «надо, чтобы
    // оставалось на том месте, где было»). nextTick — та же техника, что и у
    // scrollToFirstKpiHighlight/scrollToNewFeoNode (дождаться перерисовки
    // v-for перед обращением к DOM).
    if (restoreScroll) await restoreScroll()
  }
}

// Обновление данных «из заявок» без сброса раскрытых папок.
// Гонка 06.10 (баннер сверки показал цифры чужой субсидии после переключения) —
// тот же класс проблемы: субсидию могут переключить, пока эти три запроса ещё
// летят. Guard (useLatestRequest.ts, ПРАВИЛО №6) не даёт записать ответ по
// старой субсидии после смены selectedId.
const refreshReqGuard = useLatestRequest()
async function refreshReqData(catId?: number) {
  if (!selectedId.value) return
  const token = refreshReqGuard.next()
  // Тот же триггер обновления, что у plannedPurchaseTotals ниже (Правило №6) —
  // не в Promise.all намеренно, см. докстринг рядом с первой загрузкой выше.
  feoRowContractTotals.loadRowContractTotals(selectedId.value)
  const [totals, items, planTree] = await Promise.all([
    apiFetch<Record<number, { total: number; qty: number; total_linked?: number; qty_linked?: number; total_over?: number; qty_over?: number; forecast?: number; forecast_over?: number; plan_manual?: number }>>(`/feo-categories/planned-purchase-totals?subsidy_id=${selectedId.value}`),
    apiFetch<Record<number, FeoReqItem[]>>(`/feo-categories/planned-purchase-items?subsidy_id=${selectedId.value}`),
    apiFetch<Record<string, any>>(`/feo-categories/plan-tree?subsidy_id=${selectedId.value}`),
  ])
  if (!refreshReqGuard.isCurrent(token)) return // субсидию переключили, пока ждали ответ
  feoTreeState.planTreeByCat.value = feoTreeState.splitPlanTree(planTree)
  feoTreeExcess.loadPlanExcessApprovals(selectedId.value)
  const sums: Record<number, number> = {}
  const qtys: Record<number, number> = {}
  const sumsLinked: Record<number, number> = {}
  const qtysLinked: Record<number, number> = {}
  const sumsOver: Record<number, number> = {}
  const qtysOver: Record<number, number> = {}
  const forecasts: Record<number, { forecast: number; forecast_over: number; plan_manual: number }> = {}
  for (const [k, v] of Object.entries(totals)) {
    const totalLinked = Number(v?.total_linked || 0)
    const qtyLinked = Number(v?.qty_linked || 0)
    const totalOver = Number(v?.total_over || 0)
    const qtyOver = Number(v?.qty_over || 0)
    sums[Number(k)] = Number(v?.total || 0) - totalLinked - totalOver
    qtys[Number(k)] = Number(v?.qty || 0) - qtyLinked - qtyOver
    sumsLinked[Number(k)] = totalLinked
    qtysLinked[Number(k)] = qtyLinked
    sumsOver[Number(k)] = totalOver
    qtysOver[Number(k)] = qtyOver
    forecasts[Number(k)] = {
      forecast: Number(v?.forecast || 0),
      forecast_over: Number(v?.forecast_over || 0),
      plan_manual: Number(v?.plan_manual || 0),
    }
  }
  feoTreeState.plannedPurchaseTotals.value = sums
  feoTreeState.plannedPurchaseQty.value = qtys
  feoTreeState.plannedPurchaseTotalsLinked.value = sumsLinked
  feoTreeState.plannedPurchaseQtyLinked.value = qtysLinked
  feoTreeState.plannedPurchaseTotalsOver.value = sumsOver
  feoTreeState.plannedPurchaseQtyOver.value = qtysOver
  feoTreeState.plannedPurchaseForecast.value = forecasts
  feoTreeState.plannedItemsByCat.value = items
  feoTreeState.plannedItemsLoaded.value = true
  if (catId != null) {
    delete feoLevel5.comparisonData.value[catId]
    await feoLevel5.ensureComparison(catId)
  }
}

// ── Actions ───────────────────────────────────────
// 12-04: load FEO residuals for selected subsidy
// Тот же guard, что и refreshReqData — субсидию могли переключить за время запроса.
const residualsGuard = useLatestRequest()
async function loadResiduals() {
  if (!selectedId.value) return
  const token = residualsGuard.next()
  residualsLoading.value = true
  try {
    const data = await apiFetch<any[]>(`/feo-planned-items/residuals?subsidy_id=${selectedId.value}`)
    if (!residualsGuard.isCurrent(token)) return
    const byItemId: Record<number, any> = {}
    for (const item of data) {
      byItemId[item.feo_item_id] = item
    }
    feoResiduals.value = byItemId
  } catch (e) {
    if (residualsGuard.isCurrent(token)) console.error('Failed to load residuals', e)
  } finally {
    if (residualsGuard.isCurrent(token)) residualsLoading.value = false
  }
}

function toggleSelect(id: number) {
  if (selectedId.value === id) { selectedId.value = null; globalSubsidyId.value = null; return }
  selectedId.value = id
  globalSubsidyId.value = id
  loadFeo(id)
  loadEvents(id)
  loadResiduals()  // 12-04
}

// Sync: global → local
watch(globalSubsidyId, (id: number | null) => {
  if (id !== null && id !== selectedId.value) {
    selectedId.value = id
    loadFeo(id)
    loadEvents(id)
    loadResiduals()  // 12-04
  } else if (id === null) {
    selectedId.value = null
    feoResiduals.value = {}  // 12-04
  }
})

// startEdit/confirmDelete — тонкие прокси в SubsidyEditDialog.vue/SubsidyDeleteDialog.vue.
async function startEdit(s: SubsidyRow) {
  await subsidyEditDialogRef.value?.startEdit(s)
}
async function confirmDelete(s: SubsidyRow) {
  await subsidyDeleteDialogRef.value?.open(s)
}

// «Копия субсидии для экспериментов» (план breezy-mixing-lovelace.md, Часть Б) —
// тонкие прокси в SubsidySandboxDialog.vue, тот же приём, что confirmDelete выше.
async function openSandboxCopy(s: SubsidyRow) {
  await subsidySandboxDialogRef.value?.openCopy(s)
}
async function openSandboxDelete(s: SubsidyRow) {
  await subsidySandboxDialogRef.value?.openDelete(s)
}
async function openSandboxPromote(s: SubsidyRow) {
  await subsidySandboxDialogRef.value?.openPromote(s)
}

// Перенос закупок субсидии в другую — тонкий прокси в
// SubsidyTransferPurchasesDialog.vue, тот же приём, что у openSandboxCopy выше
// (ПРАВИЛО №6, диалог сам ведёт сравнение/применение через usePurchaseTransfer.ts).
async function openTransferPurchases(s: SubsidyRow) {
  await transferPurchasesDialogRef.value?.open(s)
}

// SubsidyDeleteDialog.vue уже убрала удалённую строку из allSubsidies оптимистично
// (единственный источник — ctx.allSubsidies, Правило №6) — здесь её не трогаем
// второй раз (кроме фильтра на всякий случай ниже). Раньше здесь был
// `await loadAll()` — полный перезапрос /dashboard/charts с loading=true, из-за
// которого вся сетка/таблица размонтировалась и на миг мигала пустым/спиннером
// (владелец, 2026-09-16: «без перезагрузки экрана и без его моргания»), а если
// ответ /dashboard/charts долетал раньше, чем DELETE — «удалённая» строка ещё и
// воскресала. Теперь вместо loadAll() — silentRefreshSubsidies(): без loading,
// без размонтирования, и recentlyDeletedIds не даёт устаревшему ответу
// воскресить эту строку, даже если запрос стартовал до DELETE.
async function onSubsidyDeleted(deletedId: number) {
  recentlyDeletedIds.add(deletedId)
  allSubsidies.value = allSubsidies.value.filter(s => s.id !== deletedId)
  await silentRefreshSubsidies()
}

// openAddFeoDialog/startFeoEdit/confirmFeoDelete — тонкие прокси в
// FeoCategoryDialog.vue/FeoCategoryDeleteDialog.vue.
function openAddFeoDialog(parentId: number | null) {
  feoCategoryDialogRef.value?.openAdd(parentId)
}
function startFeoEdit(node: FeoNode) {
  feoCategoryDialogRef.value?.openEdit(node)
}
function confirmFeoDelete(node: FeoCategory) {
  feoCategoryDeleteDialogRef.value?.open(node)
}

// ── Budget history ────────────────────────────────
function openHistoryDialog(s: any) {
  historyDialogRef.value?.open(s.id, s.name)
}

// ── C4: Draft subsidies — approve + members ────────
function canApproveSubsidy(s: SubsidyRow | null): boolean {
  if (!s) return false
  return s.status === 'draft' && authStore.hasAction('subsidy.edit')
}

async function approveSubsidy(s: SubsidyRow) {
  approvingSubsidyId.value = s.id
  try {
    const updated = await apiFetch<{ status?: string; approved_by?: number | null; approved_at?: string | null }>(
      `/subsidies/${s.id}/approve`, { method: 'POST' }
    )
    const idx = allSubsidies.value.findIndex(x => x.id === s.id)
    if (idx >= 0) {
      allSubsidies.value[idx] = {
        ...allSubsidies.value[idx]!,
        status: updated.status ?? 'approved',
        approved_by: updated.approved_by ?? null,
        approved_at: updated.approved_at ?? null,
      }
    }
    showSnack('Субсидия утверждена')
  } catch (e: any) {
    showSnack(e.detail || 'Ошибка утверждения субсидии', 'error')
  } finally {
    approvingSubsidyId.value = null
  }
}

async function openMembersDialog(s: SubsidyRow) {
  await subsidyMembersDialogRef.value?.open(s)
}

// ── Contractor override ─────────────────────────
async function openContractorOverride(s: SubsidyRow) {
  await contractorOverrideDialogRef.value?.open(s)
}

// ── Events (Мероприятия) ─────────────────────────
async function loadEvents(subsidyId: number) {
  await eventsPanelRef.value?.reload(subsidyId)
}

// «Хвост» под деревом ФЭО (владелец, 20.10.2026 — доработка после первой
// приёмки): заголовки колонок .feo-th прятались под липкой панелью при
// докрутке страницы до конца — формула max-height у .feo-table-wrap
// (FeoTreeTable.vue/subsidies.css) резервировала фиксированные 56px под
// «нижнюю строку + зазор», а реальный «хвост» (нижний padding/border
// .detail-panel, строка SubsidyBottomSections::.subsidy-bottom-row и то, что
// может быть ниже) оказался больше — первая попытка мерить зазор только до
// .subsidy-bottom-row (без неизвестных нам paddin'ов ПОСЛЕ неё) не докрыла
// расхождение на приёмке (замерено: реальный хвост ~107px против
// посчитанных 46px). Вместо повторного гадания какие ещё отступы учесть —
// меряем РЕАЛЬНОЕ расстояние от низа .feo-table-wrap до АБСОЛЮТНОГО конца
// документа (document.documentElement.scrollHeight), это по определению
// учитывает вообще всё, что рендерится ниже таблицы, независимо от того,
// что это. Эта величина не зависит от ТЕКУЩЕЙ высоты самой таблицы (если
// таблица на px выше/ниже — все, что после неё, включая конец документа,
// сдвигается на тот же px, разница не меняется) — поэтому не циклическая.
// Чтобы раскрытие «Мероприятий»/«Журнала» не сжимало таблицу (требование
// владельца: «пусть страница просто станет длиннее») — пока в DOM есть хоть
// один раскрытый раздел (.subsidy-bottom-content), пересчёт ПРОПУСКАЕТСЯ:
// --feo-tail-h остаётся замороженной на последнем значении, посчитанном при
// свёрнутых разделах. Пишем в CSS-переменную --feo-tail-h на <html> (тот же
// приём, что --feo-toolbar-h в FeoTreeToolbar.vue, Правило №6 — единственное
// место расчёта).
const detailPanelRef = ref<HTMLElement | null>(null)
let tailResizeObserver: ResizeObserver | null = null
function recomputeFeoTailHeight() {
  const root = detailPanelRef.value
  if (!root) return
  const tableWrap = root.querySelector('.feo-table-wrap') as HTMLElement | null
  if (!tableWrap) return
  if (root.querySelector('.subsidy-bottom-content')) return // раздел раскрыт — не трогаем, см. докстринг выше
  const tableWrapBottomDoc = tableWrap.getBoundingClientRect().bottom + window.scrollY
  const tail = document.documentElement.scrollHeight - tableWrapBottomDoc
  if (!Number.isFinite(tail)) return
  document.documentElement.style.setProperty('--feo-tail-h', `${Math.max(0, Math.ceil(tail))}px`)
}
onMounted(() => {
  if (typeof ResizeObserver !== 'undefined') {
    tailResizeObserver = new ResizeObserver(() => recomputeFeoTailHeight())
    // Наблюдаем за всей detail-panel — срабатывает на любое изменение
    // высоты внутри (раскрытие/загрузка дерева и т.п.), это нормально:
    // сам расчёт (.feo-table-wrap → .subsidy-bottom-row) от раскрытия
        // секций не зависит, пересчёт просто лишний раз подтверждает то же число.
    if (detailPanelRef.value) tailResizeObserver.observe(detailPanelRef.value)
  }
  window.addEventListener('resize', recomputeFeoTailHeight)
})
onUnmounted(() => {
  tailResizeObserver?.disconnect()
  tailResizeObserver = null
  window.removeEventListener('resize', recomputeFeoTailHeight)
})
watch(() => selectedId.value, () => {
  void nextTick().then(() => {
    tailResizeObserver?.disconnect()
    if (detailPanelRef.value && tailResizeObserver) tailResizeObserver.observe(detailPanelRef.value)
    recomputeFeoTailHeight()
  })
})
watch(() => loadingFeo.value, (v) => { if (!v) void nextTick().then(recomputeFeoTailHeight) })

// ── Ссылки на диалоги, вынесенные в components/subsidies/* ──
const eventsPanelRef = ref<InstanceType<typeof SubsidyBottomSections> | null>(null)
const subsidyEditDialogRef = ref<InstanceType<typeof SubsidyEditDialog> | null>(null)
const subsidyDeleteDialogRef = ref<InstanceType<typeof SubsidyDeleteDialog> | null>(null)
const subsidySandboxDialogRef = ref<InstanceType<typeof SubsidySandboxDialog> | null>(null)
const transferPurchasesDialogRef = ref<InstanceType<typeof SubsidyTransferPurchasesDialog> | null>(null)
const feoCategoryDialogRef = ref<InstanceType<typeof FeoCategoryDialog> | null>(null)
const feoCategoryDeleteDialogRef = ref<InstanceType<typeof FeoCategoryDeleteDialog> | null>(null)
const subsidyMembersDialogRef = ref<InstanceType<typeof SubsidyMembersDialog> | null>(null)
const contractorOverrideDialogRef = ref<InstanceType<typeof SubsidyContractorOverrideDialog> | null>(null)

const { loadTemplateVars } = useSubsidyTemplates()

// Контекст детали субсидии для вынесенных диалогов/компонентов (provide/inject,
// см. composables/subsidies/useSubsidyDetail.ts) — единственная точка, откуда они
// читают/пишут состояние, оставшееся в родителе. Волна 5c расширила его деревом
// ФЭО целиком (таблица/строки/Level 5/позиции из заявок/DnD/превышения/6 диалогов) —
// не второй контекст, а расширение существующего (Правило №6).
const subsidyDetailCtx = {
  router,
  allSubsidies,
  loadAll,
  silentRefreshSubsidies,
  selectedId,
  selectedSubsidy,
  feoCategories: feoTreeState.feoCategories,
  feoTree: feoTreeState.feoTree,
  flattenAll: feoTreeState.flattenAll,
  loadFeo,
  syncFeoFilled: feoTreeAmounts.syncFeoFilled,
  openAddPlannedItem: plannedItems.openAddPlannedItem,
  openConvertManualPlanToItem: plannedItems.openConvertManualPlanToItem,
  getFeoPlanManual: feoTreeAmounts.getFeoPlanManual,
  comparisonData: feoLevel5.comparisonData,
  refreshComparison: feoLevel5.refreshComparison,
  ensureComparison: feoLevel5.ensureComparison,
  refreshReqData,
  factForPlanned: feoLevel5.factForPlanned,
  photoPreview: feoLevel5.photoPreview,
  canEditFeo,
  downloadFeoTemplate,
  toggleSelect,
  canApproveSubsidy,
  approveSubsidy,
  approvingSubsidyId,
  startEdit,
  confirmDelete,
  openSandboxCopy,
  openSandboxDelete,
  openSandboxPromote,
  openTransferPurchases,
  openMembersDialog,
  openHistoryDialog,
  openContractorOverride,
  openAddFeoDialog,
  startFeoEdit,
  confirmFeoDelete,
  feoTableArea,
  feoItemsGroupBy: feoTreePrefs.feoItemsGroupBy,
  feoItemTypeFilter: feoTreePrefs.feoItemTypeFilter,
  plannedBase: feoTreePrefs.plannedBase,
  plannedSumBase: feoTreePrefs.plannedSumBase,
  plannedQtyBase: feoTreePrefs.plannedQtyBase,
  feoSearchQuery: feoTreeSearch.feoSearchQuery,
  feoSearchResults: feoTreeSearch.feoSearchResults,
  feoSearchLoading: feoTreeSearch.feoSearchLoading,
  goToFeoSearchResult: feoTreeSearch.goToFeoSearchResult,
  feoSearchOpen: feoTreeSearch.feoSearchOpen,
  onFeoSearchFocus: feoTreeSearch.onFeoSearchFocus,
  clearFeoSearch: feoTreeSearch.clearFeoSearch,
  isFeoSearchHighlighted: feoTreeSearch.isFeoSearchHighlighted,
  isOnFeoSearchPath: feoTreeSearch.isOnFeoSearchPath,
  selectedBudget: feoTreeAmounts.selectedBudget,
  selectedPlannedTotal: feoTreeAmounts.selectedPlannedTotal,
  selectedPlannedFullTotal: feoTreeAmounts.selectedPlannedFullTotal,
  selectedFree: feoTreeAmounts.selectedFree,
  selectedPaidMarkedTotal: feoTreeAmounts.selectedPaidMarkedTotal,
  selectedPaidConfirmedTotal: feoTreeAmounts.selectedPaidConfirmedTotal,
  plannedItemsByCat: feoTreeState.plannedItemsByCat,
  plannedItemsLoaded: feoTreeState.plannedItemsLoaded,
  mergedReqByCat: feoReqItems.mergedReqByCat,
  purchaseFoldersByCat: feoReqItems.purchaseFoldersByCat,
  expandedIds: feoTreePrefs.expandedIds,
  expandedReqItems: feoTreePrefs.expandedReqItems,
  expandedItemPanels: feoTreePrefs.expandedItemPanels,
  expandedPurchases: feoTreePrefs.expandedPurchases,
  expandedPlannedItems: feoTreePrefs.expandedPlannedItems,
  collapsedPlannedItems: feoTreePrefs.collapsedPlannedItems,
  feoSearch: feoTreeState.feoSearch,
  loadingComparison: feoLevel5.loadingComparison,
  feoFinDiff: feoTreeAmounts.feoFinDiff,
  feoPlannedTotalFor: feoTreeAmounts.feoPlannedTotalFor,

  // ── Волна 5c: дерево ФЭО (FeoTreeTable.vue + строки + 6 диалогов) ──
  feoResize,
  planTreeByCat: feoTreeState.planTreeByCat,
  isNodeVisible: feoTreeState.isNodeVisible,
  visibleFeoNodes: feoTreeState.visibleFeoNodes,
  unassignedFeo: feoTreeState.unassignedFeo,
  goToUnassignedFeoPurchases: () => {
    if (!selectedId.value) return
    // 06.10.2026: раньше вело на ВСЕ закупки субсидии — владелец жаловался,
    // что по клику на «22 закупки не привязаны» открывается весь реестр.
    // purchase_ids приходит уже отфильтрованным тем же aggregate_scope_expr,
    // что и счётчик (см. feo_plan_reads_tree.py) — передаём список как есть.
    const ids = feoTreeState.unassignedFeo.value.purchase_ids || []
    if (!ids.length) {
      router.push(`/orders?subsidy_id=${selectedId.value}`)
      return
    }
    router.push(`/orders?subsidy_id=${selectedId.value}&ids=${ids.join(',')}`)
  },

  expandedStageRows: feoTreePrefs.expandedStageRows,
  togglePurchaseFolder: feoTreePrefs.togglePurchaseFolder,
  toggleStageRow: feoTreePrefs.toggleStageRow,
  toggleExpand: feoTreePrefs.toggleExpand,
  togglePlannedItemFolder: feoTreePrefs.togglePlannedItemFolder,

  residualBase: feoTreeAmounts.residualBase,
  feoBudgetFor: feoTreeAmounts.feoBudgetFor,
  feoEffectiveFor: feoTreeAmounts.feoEffectiveFor,
  manualChildFeoSum: feoTreeAmounts.manualChildFeoSum,
  hasManualChildFeo: feoTreeAmounts.hasManualChildFeo,
  isAutoNode: feoTreeAmounts.isAutoNode,
  feoRollup: feoTreeAmounts.feoRollup,
  feoPurchasedFor: feoTreeAmounts.feoPurchasedFor,
  feoFactFor: feoTreeAmounts.feoFactFor,
  feoResidualBaseFor: feoTreeAmounts.feoResidualBaseFor,
  feoResidualFor: feoTreeAmounts.feoResidualFor,
  feoDisplayedFor: feoTreeAmounts.feoDisplayedFor,
  feoRemainingWithPurchasesNote: feoTreeAmounts.feoRemainingWithPurchasesNote,
  feoIsOverBudget: feoTreeAmounts.feoIsOverBudget,
  feoChildrenBudgetDiff: feoTreeAmounts.feoChildrenBudgetDiff,
  feoHasOverspentDescendant: feoTreeAmounts.feoHasOverspentDescendant,
  feoOverspentDescendantText: feoTreeAmounts.feoOverspentDescendantText,
  feoOverspentDescendantTitle: feoTreeAmounts.feoOverspentDescendantTitle,
  isAutoQtyNode: feoTreeAmounts.isAutoQtyNode,
  feoQtyRequestsFor: feoTreeAmounts.feoQtyRequestsFor,
  feoQtyDisplayFor: feoTreeAmounts.feoQtyDisplayFor,
  mergedQtyDiff: feoTreeAmounts.mergedQtyDiff,
  feoInPlanScheduleFor: feoTreeAmounts.feoInPlanScheduleFor,
  feoPlannedRequestsFor: feoTreeAmounts.feoPlannedRequestsFor,
  feoPlannedDisplayFor: feoTreeAmounts.feoPlannedDisplayFor,
  feoResidualNoteFor: feoTreeAmounts.feoResidualNoteFor,
  feoPlanConsumedNoteFor: feoTreeAmounts.feoPlanConsumedNoteFor,
  feoOrderEconomyNoteFor: feoTreeAmounts.feoOrderEconomyNoteFor,
  showManualPlanDiff: feoTreeAmounts.showManualPlanDiff,
  feoManualPlanDiffFor: feoTreeAmounts.feoManualPlanDiffFor,
  feoForecastWarningFor: feoTreeAmounts.feoForecastWarningFor,
  isAutoAmtNode: feoTreeAmounts.isAutoAmtNode,
  isManualPosLeaf: feoTreeAmounts.isManualPosLeaf,
  hasOwnPlannedAmountFor: feoTreeAmounts.hasOwnPlannedAmountFor,
  feoOwnDirectionPlanFor: feoTreeAmounts.feoOwnDirectionPlanFor,
  feoChildrenPlanManualFor: feoTreeAmounts.feoChildrenPlanManualFor,
  feoChildrenWithPlanCountFor: feoTreeAmounts.feoChildrenWithPlanCountFor,
  mergedManualPriority: feoTreeAmounts.mergedManualPriority,
  totalFeoBudget: feoTreeAmounts.totalFeoBudget,
  totalFeoEffective: feoTreeAmounts.totalFeoEffective,
  totalFeoDiff: feoTreeAmounts.totalFeoDiff,
  totalFeoInPlanSchedule: feoTreeAmounts.totalFeoInPlanSchedule,

  isSaas: feoTreeExcess.isSaas,
  excessRequestLoading: feoTreeExcess.excessRequestLoading,
  excessDecideLoading: feoTreeExcess.excessDecideLoading,
  excessFor: feoTreeExcess.excessFor,
  excessCulpritFor: feoTreeExcess.excessCulpritFor,
  excessCulpritText: feoTreeExcess.excessCulpritText,
  isExcessCulpritActual: feoTreeExcess.isExcessCulpritActual,
  excessCulpritChipTooltip: feoTreeExcess.excessCulpritChipTooltip,
  plannedItemExcessHit: feoTreeExcess.plannedItemExcessHit,
  isExcessCulpritPlannedItem: feoTreeExcess.isExcessCulpritPlannedItem,
  purchaseItemExcessHit: feoTreeExcess.purchaseItemExcessHit,
  excessFactFor: feoTreeExcess.excessFactFor,
  excessPlanFor: feoTreeExcess.excessPlanFor,
  excessPlanItemPurchaseTitle: feoTreeExcess.excessPlanItemPurchaseTitle,
  excessPlanApprovalPermanent: feoTreeExcess.excessPlanApprovalPermanent,
  excessApprovalFor: feoTreeExcess.excessApprovalFor,
  excessPendingNames: feoTreeExcess.excessPendingNames,
  excessMyPendingStep: feoTreeExcess.excessMyPendingStep,
  excessResolvedByName: feoTreeExcess.excessResolvedByName,
  excessResolvedDate: feoTreeExcess.excessResolvedDate,
  requestPlanExcessApproval: feoTreeExcess.requestPlanExcessApproval,
  decidePlanExcess: feoTreeExcess.decidePlanExcess,
  openExcessRejectDialog,

  toggleItemPanel: feoLevel5.toggleItemPanel,
  anyPlannedExpandedFor: feoLevel5.anyPlannedExpandedFor,
  toggleAllPlannedItemsForCategory: feoLevel5.toggleAllPlannedItemsForCategory,
  factForPlannedTotal: feoLevel5.factForPlannedTotal,
  factExcessReasonItems: feoLevel5.factExcessReasonItems,
  factExcessReasonRemainder: feoLevel5.factExcessReasonRemainder,
  stageChipLabelFor: feoLevel5.stageChipLabelFor,
  stageChipTitleFor: feoLevel5.stageChipTitleFor,
  stageChipColorFor: feoLevel5.stageChipColorFor,
  factStageHeaderFor: feoLevel5.factStageHeaderFor,
  planBreakdownText: feoLevel5.planBreakdownText,
  displayPlannedRowsFor: feoLevel5.displayPlannedRowsFor,
  unplannedActualFor: feoLevel5.unplannedActualFor,
  isOrphanedActual: feoLevel5.isOrphanedActual,
  comparisonPlanTotal: feoLevel5.comparisonPlanTotal,
  plannedItemIndentPx: feoLevel5.plannedItemIndentPx,
  calcDiff: feoLevel5.calcDiff,
  getDiffStyle: feoLevel5.getDiffStyle,
  stagesWithDiff: feoLevel5.stagesWithDiff,
  deletingPlannedItemId: feoLevel5.deletingPlannedItemId,
  deletePlannedItem: feoLevel5.deletePlannedItem,
  descendantCategoriesFor: feoLevel5.descendantCategoriesFor,
  movingPlannedItemId: feoLevel5.movingPlannedItemId,
  movePlannedItemToCategory: feoLevel5.movePlannedItemToCategory,
  reorderingPlannedItemId: feoLevel5.reorderingPlannedItemId,
  reorderPlannedItem: feoLevel5.reorderPlannedItem,

  feoStoppedLine: feoReqItems.feoStoppedLine,
  purchaseFolderTitle: feoReqItems.purchaseFolderTitle,
  matchedReqFor: feoReqItems.matchedReqFor,
  groupPlannedQty: feoReqItems.groupPlannedQty,
  groupPlannedTotal: feoReqItems.groupPlannedTotal,
  groupFactTotal: feoReqItems.groupFactTotal,
  reqOwnersAfter: feoReqItems.reqOwnersAfter,
  reqItemRowsFor: feoReqItems.reqItemRowsFor,
  reqRowIndent: feoReqItems.reqRowIndent,
  expandedReqItemPanels: feoReqItems.expandedReqItemPanels,
  reqPanelKey: feoReqItems.reqPanelKey,
  toggleReqItemPanel: feoReqItems.toggleReqItemPanel,
  virtGroupPurchaseIds: feoReqItems.virtGroupPurchaseIds,
  virtCart: feoReqItems.virtCart,
  virtEdit: feoReqItems.virtEdit,
  virtDelete: feoReqItems.virtDelete,
  reqItemPlanned: feoReqItems.reqItemPlanned,
  reqItemActual: feoReqItems.reqItemActual,
  mapReqItem: feoReqItems.mapReqItem,
  purchaseFoldersFor: feoReqItems.purchaseFoldersFor,
  kpiReqRowClass,
  kpiItemRowClass,
  kpiFolderClass,
  groupStatuses: feoReqItems.groupStatuses,

  dragNodeId: feoTreeDnd.dragNodeId,
  dragOverId: feoTreeDnd.dragOverId,
  onDragStart: feoTreeDnd.onDragStart,
  onDragOver: feoTreeDnd.onDragOver,
  onDragLeave: feoTreeDnd.onDragLeave,
  onDrop: feoTreeDnd.onDrop,
  onDropToRoot: feoTreeDnd.onDropToRoot,
  onDragEnd: feoTreeDnd.onDragEnd,
  reorderFeoNode: feoTreeDnd.reorderFeoNode,
  inlineBudgetId: feoTreeDnd.inlineBudgetId,
  inlineBudgetVal: feoTreeDnd.inlineBudgetVal,
  inlineInputEl: feoTreeDnd.inlineInputEl,
  startInlineBudget: feoTreeDnd.startInlineBudget,
  saveInlineBudget: feoTreeDnd.saveInlineBudget,
  cancelInlineBudget: feoTreeDnd.cancelInlineBudget,
  inlineQtyId: feoTreeDnd.inlineQtyId,
  inlineQtyVal: feoTreeDnd.inlineQtyVal,
  inlineQtyInputEl: feoTreeDnd.inlineQtyInputEl,
  startInlineQty: feoTreeDnd.startInlineQty,
  saveInlineQty: feoTreeDnd.saveInlineQty,
  cancelInlineQty: feoTreeDnd.cancelInlineQty,
  inlineAmtId: feoTreeDnd.inlineAmtId,
  inlineAmtVal: feoTreeDnd.inlineAmtVal,
  inlineAmtInputEl: feoTreeDnd.inlineAmtInputEl,
  startInlineAmt: feoTreeDnd.startInlineAmt,
  saveInlineAmt: feoTreeDnd.saveInlineAmt,

  canUndoFeo: feoUndo.canUndoFeo,
  canRedoFeo: feoUndo.canRedoFeo,
  feoUndoLabel: feoUndo.feoUndoLabel,
  feoRedoLabel: feoUndo.feoRedoLabel,
  performFeoUndo: feoUndo.performFeoUndo,
  performFeoRedo: feoUndo.performFeoRedo,
  registerCategoryMoveUndo: feoTreeDnd.registerCategoryMoveUndo,

  openAlignBudgetConfirm,
  openReqItemEdit,
  openReqItemEditFromActual,
  confirmReqItemDelete,
  openWishItemFeoEdit,
  loadResiduals,
  mobile,

  openMapDialog: plannedItems.openMapDialog,
  openCreatePlannedFromActual: plannedItems.openCreatePlannedFromActual,
  openEditPlannedItem: plannedItems.openEditPlannedItem,
  openEditCategoryPlan: plannedItems.openEditCategoryPlan,
  mapTarget: plannedItems.mapTarget,
  mapCategoryId: plannedItems.mapCategoryId,
  applyMapping: plannedItems.applyMapping,
}
provideSubsidyDetail(subsidyDetailCtx)

// kpiNodeClass/activeKpi нужны функциям подсветки строк дерева выше (kpiReqRowClass/
// kpiItemRowClass/kpiFolderClass) — тот же module-singleton экземпляр, что получит
// SubsidyKpiCards.vue и FeoTreeRow.vue, вызвав useKpiDrilldown(ctx) самостоятельно.
const kpi = useKpiDrilldown(subsidyDetailCtx)

// Смена режима плана сбрасывает состав KPI-подсветки (те же id при 'manual'/'requests'/
// 'purchases' складываются иначе) — `kpi` объявлен как const выше по СКРИПТУ (не внутри
// callback'а), watch-коллбэк выполнится только при реальном изменении plannedBase (после
// полной инициализации), поэтому обращение к kpi здесь безопасно (тот же приём, что был
// в файле до разбиения).
watch(feoTreePrefs.plannedBase, () => {
  if (kpi.activeKpi.value && feoTreeState.plannedItemsLoaded.value) kpi.applyKpiExpansion()
})

onMounted(() => {
  loadAll()
  loadTemplateVars()
  // Ctrl+Z/Ctrl+Y дерева плана (владелец, п.4 волны 4, 2026-09-13) — глобальный
  // слушатель на window: дерево не всегда в фокусе, а хоткей должен работать,
  // пока открыта карточка субсидии. Сам обработчик (useFeoUndoStack.ts) сам
  // проверяет, не печатает ли человек в поле/не открыт ли диалог — здесь только
  // подписка/отписка.
  window.addEventListener('keydown', handleFeoUndoKeydown)
  window.addEventListener('subsidy-data-changed', refreshVisibleSubsidy)
})
onUnmounted(() => {
  window.removeEventListener('keydown', handleFeoUndoKeydown)
  window.removeEventListener('subsidy-data-changed', refreshVisibleSubsidy)
})

// Тихое обновление видимой субсидии (список + дерево ФЭО текущей, без
// спиннера) — общая функция для keep-alive (ниже) и для реакции на reduce
// в окне «Где взять деньги» (владелец, жалоба 13.10.2026, п.1: красное
// «превышение» в дереве за окном не пропадало после уменьшения).
function refreshVisibleSubsidy() {
  if (allSubsidies.value.length) silentRefreshSubsidies(); else loadAll()
  if (selectedId.value) loadFeo(selectedId.value)
}

// keep-alive (App.vue, 2026-10-13) — вся логика в composables/useSubsidiesPageCache.ts.
useSubsidiesPageCache({
  keydownHandler: handleFeoUndoKeydown,
  refresh: refreshVisibleSubsidy,
})

const funding = useFundingSources()
watch(() => funding.planChanged.value, (v) => {
  if (v && v.subsidyId === selectedId.value) refreshVisibleSubsidy()
})
</script>
