<template>
  <v-container fluid class="pa-4">
    <!-- Consent banner: pending wish participations -->
    <v-expand-transition>
      <div v-if="pendingWishConsents.length" class="mb-4">
        <div class="d-flex align-center mb-2" style="gap:8px">
          <v-icon color="orange" size="20">mdi-bell-ring</v-icon>
          <span class="font-weight-bold">Требуется ваше согласие на заявки</span>
          <v-chip color="orange" size="x-small" variant="tonal">{{ pendingWishConsents.length }}</v-chip>
        </div>
        <v-row dense>
          <v-col
            v-for="pc in pendingWishConsents"
            :key="pc.wish_id"
            cols="12"
            sm="6"
            md="4"
          >
            <v-card variant="outlined" style="border-color: rgb(251,146,60)" class="pa-3">
              <div class="font-weight-medium mb-1">{{ pc.title }}</div>
              <div class="text-caption text-medium-emphasis mb-2">
                Добавил: <b>{{ pc.added_by_name || '—' }}</b>
                <span v-if="pc.created_at"> · {{ pc.created_at.split('T')[0] }}</span>
              </div>
              <div class="d-flex" style="gap:8px">
                <v-btn
                  color="success"
                  size="small"
                  variant="tonal"
                  :loading="consentLoading === pc.wish_id + '_a'"
                  @click="respondWishConsent(pc.wish_id, true)"
                >Принять</v-btn>
                <v-btn
                  color="error"
                  size="small"
                  variant="tonal"
                  :loading="consentLoading === pc.wish_id + '_d'"
                  @click="respondWishConsent(pc.wish_id, false)"
                >Отклонить</v-btn>
              </div>
            </v-card>
          </v-col>
        </v-row>
      </div>
    </v-expand-transition>

    <!-- Header -->
    <div class="d-flex align-center mb-4 flex-wrap" style="gap:12px">
      <div>
        <h1 class="text-h5 font-weight-bold">Заявки на закупку</h1>
        <span class="text-body-2 text-medium-emphasis">
          {{ activeTab === 'my' ? 'Мои заявки' : activeTab === 'incoming' ? 'На согласование мне' : 'Заявки сотрудников' }}
        </span>
      </div>
      <v-spacer />
      <v-btn-toggle
        v-if="!mobile && activeTab === 'my'"
        v-model="viewMode"
        mandatory
        density="compact"
        variant="outlined"
        divided
        class="ml-1"
      >
        <v-btn value="table" size="small" icon="mdi-table" />
        <v-btn value="cards" size="small" icon="mdi-view-grid" />
      </v-btn-toggle>
      <RegistryExportButton
        title="Заявки на закупку"
        :get-columns="getWishExportColumns"
        :get-rows="getWishExportRows"
        :get-capture-el="() => registryArea"
        @error="(m) => ctx.showSnack(m, 'error')"
      />
      <v-btn variant="tonal" color="primary" size="small" prepend-icon="mdi-refresh" :loading="loading" @click="reloadActiveTab">
        Обновить
      </v-btn>
      <v-btn variant="tonal" size="small" prepend-icon="mdi-view-column" @click="showWishColumnPicker = true">
        Колонки
      </v-btn>
    </div>

    <!-- Tabs (visible to all authenticated users) + «Новая заявка» в той же строке
         (владелец, чек-лист С16): открывает ТО ЖЕ окно, что и плавающий «+» ниже
         (onCreate — один обработчик, второй механизм не заводим, ПРАВИЛО №6).
         flex-wrap: на узких экранах кнопка переносится под вкладки, а не ломает
         строку вкладок — у v-tabs свой горизонтальный скролл/стрелки при нехватке
         места, их ширину не трогаем. -->
    <div class="d-flex align-center flex-wrap mb-4" style="gap:12px">
      <v-tabs v-model="activeTab">
        <v-tab value="my">Мои заявки</v-tab>
        <v-tab value="incoming">
          На согласование мне
          <!-- Владелец (мобильные карточки, 2026-10-05): сколько заявок реально ждут
               РЕШЕНИЯ ТЕКУЩЕГО пользователя (canDecideFromList — тот же предикат, что
               у кнопок «Одобрить»/«Отклонить»), не просто «сколько submitted». Данные
               входящих уже грузятся при входе в раздел (onMounted ниже), досрочной
               подгрузки не требуется — см. отчёт исполнителя. -->
          <v-chip v-if="incomingAwaitingCount" size="x-small" color="orange" variant="tonal" class="ml-2">
            {{ incomingAwaitingCount }}
          </v-chip>
        </v-tab>
        <v-tab v-if="ctx.isManagerOrAdmin.value" value="all">Заявки сотрудников</v-tab>
        <v-tab value="waiting_funds">
          Лист ожидания
          <v-chip v-if="wishCounts['waiting_funds']" size="x-small" color="amber-darken-2" variant="tonal" class="ml-2">
            {{ wishCounts['waiting_funds'] }}
          </v-chip>
        </v-tab>
      </v-tabs>
      <v-spacer />
      <v-btn
        v-if="activeTab === 'my'"
        color="primary"
        prepend-icon="mdi-plus"
        @click="onCreate"
      >
        Новая заявка
      </v-btn>
    </div>

    <WishFilterPanel
      v-model:search-text="searchText"
      :filters="filters"
      :account-options="accountOptions"
      :org-options-filtered="orgOptionsFiltered"
      :reset-filters="resetFilters"
      :mobile="mobile"
    />

    <!-- Владелец (поиск на телефоне, 2026-10-05): ничего не найдено по searchText —
         одно место для всех трёх вкладок (ПРАВИЛО №6), вместо «no-data» самой
         таблицы/карточек вкладки (её трогать нельзя — файл другого исполнителя). -->
    <div v-if="searchEmptyState" class="text-center py-10">
      <div class="text-body-1 text-medium-emphasis mb-3">Ничего не найдено по «{{ searchText.trim() }}»</div>
      <v-btn variant="tonal" prepend-icon="mdi-filter-off" @click="searchText = ''">Сбросить поиск</v-btn>
    </div>

    <!-- ── MY WISHES TAB ── -->
    <div v-if="activeTab === 'my'">
      <!-- Массовый выбор (29.10.2026) — панель действий над выбранными заявками,
           см. useWishBulkActions.ts/WishBulkBar.vue. Один компонент на все три
           вкладки, items для выполнения действия — items текущей вкладки. -->
      <WishBulkBar
        :selected-count="bulk.selected.value.length"
        :dialog="bulk.bulkDialog"
        @action="a => bulk.openBulkConfirm(a, myWishesFiltered)"
        @confirm="bulk.runBulkAction"
        @close="bulk.closeBulkDialog"
        @clear="bulk.clearSelection"
      />
      <WishMyTab
        v-if="!searchEmptyState"
        ref="wishMyTabRef"
        :items="myWishesFiltered"
        :headers="wishHeaders"
        :loading="loading"
        :col-filters="colFilters"
        :col-sort="colSort"
        :subsidy-name-options="wishSubsidyNameOptions"
        :effective-view="effectiveView"
        :paged-wishes="pagedWishes"
        :cards-page="cardsPage"
        :cards-total-pages="cardsTotalPages"
        :downloading-excel-id="downloadingExcelId"
        :submitting-id="submittingId"
        :deleting-id="deletingId"
        :selected="bulk.selected.value"
        @open-edit="onOpenEdit"
        @submit="onSubmitWish"
        @delete="onDeleteWish"
        @force-status="onForceStatus"
        @convert="onConvert"
        @kanban="onKanban"
        @download-excel="onDownloadExcel"
        @update:cards-page="v => cardsPage = v"
        @update:selected="v => bulk.selected.value = v"
      />
      <!-- FAB to create new wish — владелец (чек-лист С16): тот же размер/форма,
           что у кнопки мессенджера (App.vue), и в одну колонку с ней (общие
           CSS-переменные --gala-fab-* из App.vue, ПРАВИЛО №6 — одна база
           геометрии, а не свои числа тут). -->
      <v-btn
        icon="mdi-plus"
        color="primary"
        size="default"
        style="position:fixed;bottom:calc(var(--gala-fab-bottom-base) - var(--gala-fab-size) - var(--gala-fab-gap));right:var(--gala-fab-right);z-index:var(--gala-fab-zindex)"
        elevation="6"
        @click="onCreate"
      />
    </div>

    <!-- ── INCOMING FOR APPROVAL TAB ── -->
    <div v-if="activeTab === 'incoming' && !searchEmptyState">
      <WishBulkBar
        :selected-count="bulk.selected.value.length"
        :dialog="bulk.bulkDialog"
        @action="a => bulk.openBulkConfirm(a, incomingWishesFiltered)"
        @confirm="bulk.runBulkAction"
        @close="bulk.closeBulkDialog"
        @clear="bulk.clearSelection"
      />
      <WishIncomingTab
        :items="incomingWishesFiltered"
        :headers="wishHeaders"
        :loading="loadingIncoming"
        :col-filters="colFilters"
        :col-sort="colSort"
        :subsidy-name-options="wishSubsidyNameOptions"
        :downloading-excel-id="downloadingExcelId"
        :approving-id="approvingId"
        :deleting-id="deletingId"
        :mobile="mobile"
        :selected="bulk.selected.value"
        @open-edit="onOpenEdit"
        @kanban="onKanban"
        @approve="onApprove"
        @reject="onReject"
        @delete="onDeleteWish"
        @download-excel="onDownloadExcel"
        @open-approve-sheet="onOpenApproveSheet"
        @update:selected="v => bulk.selected.value = v"
      />
    </div>

    <!-- ── ALL WISHES TAB (manager/admin) ── -->
    <div v-if="ctx.isManagerOrAdmin.value && activeTab === 'all' && !searchEmptyState">
      <WishBulkBar
        :selected-count="bulk.selected.value.length"
        :dialog="bulk.bulkDialog"
        @action="a => bulk.openBulkConfirm(a, allWishesFiltered)"
        @confirm="bulk.runBulkAction"
        @close="bulk.closeBulkDialog"
        @clear="bulk.clearSelection"
      />
      <WishAllTab
        :items="allWishesFiltered"
        :headers="wishHeadersAll"
        :loading="loadingAll"
        :col-filters="colFilters"
        :col-sort="colSort"
        :subsidy-name-options="wishSubsidyNameOptions"
        :downloading-excel-id="downloadingExcelId"
        :approving-id="approvingId"
        :deleting-id="deletingId"
        :selected="bulk.selected.value"
        :all-filter="allFilter"
        :all-filters="allFilters"
        :wish-counts="wishCounts"
        :all-wishes-truncated="allWishesTruncated"
        :mobile="mobile"
        @filter-change="onAllFilterChange"
        @open-edit="onOpenEdit"
        @kanban="onKanban"
        @approve="onApprove"
        @reject="onReject"
        @convert="onConvert"
        @delete="onDeleteWish"
        @download-excel="onDownloadExcel"
        @open-approve-sheet="onOpenApproveSheet"
        @update:selected="v => bulk.selected.value = v"
      />
    </div>

    <!-- ── WAITING FUNDS TAB ── -->
    <div v-if="activeTab === 'waiting_funds' && !searchEmptyState">
      <v-alert
        type="info"
        variant="tonal"
        color="amber-darken-2"
        icon="mdi-clock-outline"
        class="mb-4"
      >
        <div class="d-flex align-center justify-space-between flex-wrap ga-2">
          <div>
            <strong>Лист ожидания:</strong> потребность в закупках подтверждена, но средства в текущем ФЭО ещё не выделены.
            При появлении экономии или корректировке плана переведите заявку в План закупок.
          </div>
          <div v-if="waitingFundsSummary.count > 0" class="text-body-2 font-weight-bold">
            В очереди: {{ waitingFundsSummary.count }} на сумму {{ formatMoney(waitingFundsSummary.total) }} ₽
          </div>
        </div>
      </v-alert>
      <WishBulkBar
        :selected-count="bulk.selected.value.length"
        :dialog="bulk.bulkDialog"
        @action="a => bulk.openBulkConfirm(a, allWishesFiltered)"
        @confirm="bulk.runBulkAction"
        @close="bulk.closeBulkDialog"
        @clear="bulk.clearSelection"
      />
      <WishAllTab
        :items="allWishesFiltered"
        :headers="wishHeadersAll"
        :loading="loadingAll"
        :col-filters="colFilters"
        :col-sort="colSort"
        :subsidy-name-options="wishSubsidyNameOptions"
        :downloading-excel-id="downloadingExcelId"
        :approving-id="approvingId"
        :deleting-id="deletingId"
        :selected="bulk.selected.value"
        :all-filter="allFilter"
        :all-filters="allFilters"
        :wish-counts="wishCounts"
        :all-wishes-truncated="allWishesTruncated"
        :mobile="mobile"
        @filter-change="onAllFilterChange"
        @open-edit="onOpenEdit"
        @kanban="onKanban"
        @approve="onApprove"
        @reject="onReject"
        @convert="onConvert"
        @delete="onDeleteWish"
        @download-excel="onDownloadExcel"
        @open-approve-sheet="onOpenApproveSheet"
        @update:selected="v => bulk.selected.value = v"
      />
    </div>

    <WishFormDialog
      ref="formDialogRef"
      :mobile="mobile"
      :reload-active-tab="reloadActiveTab"
      :load-wishes="loadWishes"
      :load-all-wishes="loadAllWishes"
    />

    <!-- Владелец (мобильные карточки, 2026-10-05): ОДИН экземпляр шита «Одобрить…»
         на все мобильные карточки вкладок «На согласование мне»/«Заявки сотрудников»
         (ПРАВИЛО №6) — компонент создаёт параллельный исполнитель
         (components/wishes/WishApproveSheet.vue), контракт пропсов/эмитов
         зафиксирован в задании сессии. distribute → тот же onKanban, что у кнопки
         «Распределить» в таблицах; quick-approve → actions.approveWish через
         formDialogRef, тот же путь, что у «Одобрить без согласования остальных»
         в WishFormDialog.vue. -->
    <WishApproveSheet
      v-model="approveSheetOpen"
      :wish-number="approveSheetWish?.id ?? ''"
      :items-count="approveSheetWish?.items_count ?? null"
      :can-waive-tz="canWaiveTz"
      :tz-not-required="approveSheetTzNotRequired"
      :loading="approvingId === approveSheetWish?.id"
      @update:tz-not-required="v => approveSheetTzNotRequired = v"
      @distribute="onApproveSheetDistribute"
      @quick-approve="onApproveSheetQuickApprove"
    />

    <!-- Владелец, 2026-09-02: редактор колонок ОДИН на все три вкладки заявок
         («Мои» / «На согласование мне» / «Заявки сотрудников») — набор колонок
         у них одинаковый, раздельная настройка заставила бы настраивать
         одно и то же трижды. -->
    <ColumnConfigDialog
      v-model="showWishColumnPicker"
      :all-columns="allWishColumns"
      :state="wishColState"
      :show-width="true"
      :toggle-visible="wishToggleVisible"
      :set-position="wishSetPosition"
      :set-width="wishSetWidth"
      :reset="wishResetColumns"
    />

  </v-container>
</template>

<script setup lang="ts">
// WishesView.vue — оркестратор модуля «Заявки». Разбит на компоненты/композаблы
// (см. components/wishes/*.vue, composables/wishes/*.ts) без изменения поведения —
// тот же набор apiFetch-путей, текстов, условий видимости, snackbar. Остаётся
// здесь: три load* + loadWishCounts, onMounted (порядок как раньше), watch(activeTab),
// баннер согласий, хедер, useCardView. Вся форма/действия над одной заявкой —
// WishFormDialog.vue (через ref + defineExpose, единственно возможный способ
// открыть карточку строкой из таблицы — см. комментарий в этом файле).
import { computed, onMounted, ref, watch } from 'vue'
import { formatMoney } from '@/utils/formatMoney'
import { formatAdvanceTitle } from '@/utils/advanceTitle'
import { usePageCache } from '@/composables/usePageCache'
import { useRoute, useRouter } from 'vue-router'
import { apiFetch } from '@/api'
import RegistryExportButton from '@/components/RegistryExportButton.vue'
import ColumnConfigDialog from '@/components/ColumnConfigDialog.vue'
import { useCardView } from '@/composables/useCardView'
import { provideWishesContext } from '@/composables/wishes/useWishesContext'
import { useWishFilters } from '@/composables/wishes/useWishFilters'
import { useWishColumnMenu } from '@/composables/wishes/useWishColumnMenu'
import { canDecideFromList } from '@/composables/wishes/useWishActions'
import { useWishBulkActions } from '@/composables/wishes/useWishBulkActions'
import { ACTIONS } from '@/constants/permissionActions'
import WishFilterPanel from '@/components/wishes/WishFilterPanel.vue'
import WishMyTab from '@/components/wishes/WishMyTab.vue'
import WishIncomingTab from '@/components/wishes/WishIncomingTab.vue'
import WishAllTab from '@/components/wishes/WishAllTab.vue'
import WishBulkBar from '@/components/wishes/WishBulkBar.vue'
import WishFormDialog from '@/components/wishes/WishFormDialog.vue'
import WishApproveSheet from '@/components/wishes/WishApproveSheet.vue'
import type { Wish, Subsidy, FeoCategory, EventItem, User, PendingWishConsent } from '@/composables/wishes/wishTypes'

const route = useRoute()
const router = useRouter()
const ctx = provideWishesContext()

// Tabs
const activeTab = ref('my')

// My wishes
const myWishes = ref<Wish[]>([])
const loading = ref(false)

// All wishes (manager/admin — subordinates)
const allWishes = ref<Wish[]>([])
const loadingAll = ref(false)
const allFilter = ref('submitted')

// Incoming for approval (assigned_to = me)
const incomingWishes = ref<Wish[]>([])
const loadingIncoming = ref(false)
const allFilters = [
  { value: 'all', label: 'Все' },
  { value: 'draft', label: 'Черновики' },
  { value: 'submitted', label: 'Отправленные' },
  { value: 'approved', label: 'Одобренные' },
  { value: 'waiting_funds', label: 'Лист ожидания' },
  { value: 'rejected', label: 'Отклонённые' },
  { value: 'converted', label: 'Конвертированные' },
]

const waitingFundsSummary = computed(() => {
  const items = allWishes.value.filter(w => w.status === 'waiting_funds')
  const total = items.reduce((sum, w) => sum + (Number(w.estimated_price) || 0), 0)
  return { count: items.length, total }
})

// Счётчики по вкладкам (GET /wishes/counts) — накопительные множества статусов.
const wishCounts = ref<Record<string, number>>({})

const {
  filters,
  accountOptions,
  orgOptionsFiltered,
  buildFilterParams,
  resetFilters,
} = useWishFilters({ allOrgs: ctx.allOrgs, onChange: () => reloadActiveTab() })

const {
  allWishColumns,
  wishColState,
  wishToggleVisible,
  wishSetPosition,
  wishSetWidth,
  wishResetColumns,
  wishHeaders,
  wishHeadersAll,
  getWishExportColumns,
  getWishExportRows,
  colFilters,
  colSort,
  searchText,
  myWishesFiltered,
  incomingWishesFiltered,
  allWishesFiltered,
  wishSubsidyNameOptions,
  showWishColumnPicker,
} = useWishColumnMenu({ myWishes, incomingWishes, allWishes, activeTab })

// Владелец (поиск на телефоне, 2026-10-05): пустой результат поиска — единый
// текст + «Сбросить поиск» на все три вкладки (см. шаблон выше). searchText
// живёт в useWishColumnMenu.ts (ПРАВИЛО №6 — тот же конвейер applyColFilters,
// что и остальные фильтры/сортировка колонок), не сбрасывается при переключении
// вкладок — ref общий на компонент.
const activeWishesFiltered = computed(() => {
  if (activeTab.value === 'my') return myWishesFiltered.value
  if (activeTab.value === 'incoming') return incomingWishesFiltered.value
  return allWishesFiltered.value
})
const searchEmptyState = computed(() =>
  !!searchText.value.trim() && activeWishesFiltered.value.length === 0,
)

// Владелец (16.10.2026, «Авансовые видны в Заявках»): авансовый отчёт —
// частный случай заявки; у части авансовых (заведённых загрузчиком, минуя
// обычный путь создания) нет заявки-компаньона (Purchase.wish_id IS NULL) —
// такие отчёты не были видны в «Заявках» вовсе. GET /wishes/standalone-advances
// (отдельный лёгкий endpoint, не меняет форму ответа GET /wishes/ — ПРАВИЛО №6,
// её читают несколько потребителей, см. docstring бэкенда) отдаёт их с той же
// видимостью, что и закупки этого пользователя. Превращаем в псевдо-Wish с
// id=-purchase_id (гарантированно не пересекается с реальными id заявок) —
// строка попадает в ту же таблицу/поиск/выгрузку, что обычные заявки.
function advanceToPseudoWish(a: any): Wish {
  return {
    id: -a.purchase_id,
    purchase_id: a.purchase_id,
    is_advance: true,
    org_id: a.org_id,
    subsidy_id: a.subsidy_id,
    subsidy_name: a.subsidy_name,
    title:
      a.advance_title ||
      formatAdvanceTitle({
        subsidyName: a.subsidy_name,
        recipientName: a.reimbursement_user_name,
        amount: a.total_amount ?? a.planned_total_price ?? a.amount,
        subject: a.subject,
        number: a.registry_number || a.purchase_number || a.id,
      }) ||
      (a.registry_number ? `Авансовый отчёт ${a.registry_number}` : 'Авансовый отчёт'),
    status: 'advance' as any,
    created_by: a.reimbursement_user_id || a.assigned_user_id || 0,
    creator_name: a.reimbursement_user_name || a.assigned_user_name || '—',
    registry_number: a.registry_number,
    items_total: a.amount,
    created_at: '',
    updated_at: '',
  } as Wish
}

async function loadStandaloneAdvances(extra: Record<string, any> = {}): Promise<Wish[]> {
  try {
    const rows = await apiFetch<any[]>('/wishes/standalone-advances' + buildFilterParams(extra))
    return (rows || []).map(advanceToPseudoWish)
  } catch {
    // Авансовые — дополнение к списку заявок, не критично для его работы.
    return []
  }
}

async function loadWishes() {
  loading.value = true
  try {
    const [wishes, advances] = await Promise.all([
      apiFetch<Wish[]>('/wishes/' + buildFilterParams({ mine_only: true })),
      loadStandaloneAdvances({ mine_only: true }),
    ])
    myWishes.value = [...wishes, ...advances]
  } catch (e: any) {
    ctx.showSnack(`Ошибка загрузки заявок: ${e?.message || e?.payload?.message || 'неизвестная ошибка'}`, 'error')
  } finally {
    loading.value = false
  }
}

async function loadAllWishes() {
  loadingAll.value = true
  try {
    // Владелец, 2026-09-01: «Все» больше не значит «без статуса» — передаём status
    // ЯВНО всегда, включая 'all', которое сервер трактует как «действительно всё».
    const [wishes, advances] = await Promise.all([
      apiFetch<Wish[]>('/wishes/' + buildFilterParams({ subordinates_only: true, status: allFilter.value })),
      loadStandaloneAdvances(),
    ])
    allWishes.value = [...wishes, ...advances]
    loadWishCounts()
  } catch (e: any) {
    ctx.showSnack(`Ошибка загрузки заявок: ${e?.message || e?.payload?.message || 'неизвестная ошибка'}`, 'error')
  } finally {
    loadingAll.value = false
  }
}

// Счётчики вкладок — тот же scope видимости (subordinates_only), COUNT()-ом на бэке.
async function loadWishCounts() {
  try {
    wishCounts.value = await apiFetch<Record<string, number>>('/wishes/counts' + buildFilterParams({ subordinates_only: true }))
  } catch {
    // Счётчики — не критичны для работы списка, тихо оставляем прежние значения
  }
}

// Владелец, 2026-09-01: «показаны первые N из M» вместо молчаливой обрезки (limit=50 на бэке).
const allWishesTruncated = computed(() => {
  const total = wishCounts.value[allFilter.value]
  if (total === undefined) return null
  return allWishes.value.length < total ? total : null
})

// Владелец (мобильные карточки, 2026-10-05): счётчик на вкладке «На согласование
// мне» — сколько заявок реально ждут решения ТЕКУЩЕГО пользователя: как прямые
// права (canDecideFromList), так и шаги цепочки согласования (approvals с
// pending для currentUserId или очередь /approvals/my-pending).
const pendingMyWishIds = ref<Set<number>>(new Set())

const incomingAwaitingCount = computed(() =>
  incomingWishes.value.filter(w => {
    if (canDecideFromList(w, ctx)) return true
    if (w.status !== 'submitted' || w.stopped_at) return false
    if (pendingMyWishIds.value.has(w.id)) return true
    const approvals = (w as any).approvals
    return Array.isArray(approvals) && approvals.some(
      (a: any) => a.user_id === ctx.currentUserId && a.status === 'pending',
    )
  }).length,
)

async function loadIncoming() {
  loadingIncoming.value = true
  try {
    const [data, myPending] = await Promise.all([
      apiFetch<Wish[]>('/wishes/' + buildFilterParams({ assigned_to_me: true })),
      apiFetch<Array<{ kind: string; wish_id?: number }>>('/approvals/my-pending', { background: true }).catch(() => []),
    ])
    incomingWishes.value = data || []
    pendingMyWishIds.value = new Set(
      (myPending || [])
        .filter(item => item.kind === 'wish' && typeof item.wish_id === 'number')
        .map(item => item.wish_id as number),
    )
  } catch (e: any) {
    ctx.showSnack(`Ошибка загрузки входящих заявок: ${e?.message || e?.payload?.message || 'неизвестная ошибка'}`, 'error')
    incomingWishes.value = []
  } finally {
    loadingIncoming.value = false
  }
}

async function reloadActiveTab() {
  if (activeTab.value === 'my') await loadWishes()
  else if (activeTab.value === 'incoming') await loadIncoming()
  else if (activeTab.value === 'all') await loadAllWishes()
  else if (activeTab.value === 'waiting_funds') {
    allFilter.value = 'waiting_funds'
    await loadAllWishes()
  }
}

function onAllFilterChange(v: string) {
  allFilter.value = v
  loadAllWishes()
}

// ── Массовый выбор заявок (29.10.2026) — панель действий (WishBulkBar.vue),
// общая на все три вкладки; items для выполнения действия передаются на месте
// вызова (см. @action в шаблоне выше), composable сам не знает активную вкладку.
const bulk = useWishBulkActions({ ctx, showSnack: ctx.showSnack, reloadActiveTab })

// ── Форма/действия над одной заявкой живут в WishFormDialog.vue (defineExpose) ──
const formDialogRef = ref<InstanceType<typeof WishFormDialog> | null>(null)
function onCreate() { formDialogRef.value?.openCreate() }
function onOpenEdit(w: Wish) {
  // Авансовый без заявки-компаньона (псевдо-строка, см. advanceToPseudoWish) —
  // открывает карточку авансового отчёта, не форму заявки (её у него нет).
  if ((w as any).is_advance) {
    router.push(`/advance-reports/${(w as any).purchase_id}/edit`)
    return
  }
  formDialogRef.value?.openEdit(w)
}
function onSubmitWish(w: Wish) { formDialogRef.value?.submitWish(w) }
function onDeleteWish(w: Wish) { formDialogRef.value?.deleteWish(w) }
function onApprove(w: Wish) { formDialogRef.value?.approveWish(w) }
function onReject(w: Wish) { formDialogRef.value?.openRejectDialog(w) }
function onKanban(w: Wish) { formDialogRef.value?.openKanbanDialog(w) }
function onConvert(w: Wish) { formDialogRef.value?.openConvertDialog(w) }
function onForceStatus(w: Wish) { formDialogRef.value?.openRowForceStatus(w) }
function onDownloadExcel(w: Wish, withPhotos: boolean) { formDialogRef.value?.downloadWishExcel(w, withPhotos) }

// ── Мобильные карточки (2026-10-05): шит «Одобрить…» (WishApproveSheet.vue,
// файл параллельного исполнителя) — один экземпляр на все карточки Incoming/All. ──
const approveSheetOpen = ref(false)
const approveSheetWish = ref<Wish | null>(null)
const approveSheetTzNotRequired = ref(false)
// Право «Без ТЗ» — тот же predicate, что в WishFormDialog.vue/useWishForm.ts:622
// (can(ACTIONS.PURCHASE_TZ_WAIVE)), посчитан здесь напрямую через ctx.can —
// useWishForm.ts инстанциируется только внутри WishFormDialog.vue (файл другого
// исполнителя, его не трогаем) и не экспонирует canWaiveTz наружу.
const canWaiveTz = computed(() => ctx.can(ACTIONS.PURCHASE_TZ_WAIVE!))
function onOpenApproveSheet(w: Wish) {
  approveSheetWish.value = w
  approveSheetTzNotRequired.value = false
  approveSheetOpen.value = true
}
function onApproveSheetDistribute() {
  if (!approveSheetWish.value) return
  approveSheetOpen.value = false
  onKanban(approveSheetWish.value)
}
async function onApproveSheetQuickApprove() {
  if (!approveSheetWish.value) return
  await formDialogRef.value?.approveWish(approveSheetWish.value, approveSheetTzNotRequired.value)
  approveSheetOpen.value = false
}

// Индикаторы загрузки для кнопок в строках таблиц — читаются реактивно из
// WishFormDialog.vue (владеет useWishActions), см. её defineExpose.
const submittingId = computed(() => formDialogRef.value?.submittingId ?? null)
const deletingId = computed(() => formDialogRef.value?.deletingId ?? null)
const approvingId = computed(() => formDialogRef.value?.approvingId ?? null)
const downloadingExcelId = computed(() => formDialogRef.value?.downloadingExcelId ?? null)

// «Registry area» для RegistryExportButton — то же самое, что было ref="registryArea"
// в исходном шаблоне (обёртка вокруг таблицы/карточек вкладки «Мои», без FAB).
const wishMyTabRef = ref<InstanceType<typeof WishMyTab> | null>(null)
const registryArea = computed(() => (wishMyTabRef.value as any)?.$el ?? null)

// Consent banner state
const pendingWishConsents = ref<PendingWishConsent[]>([])
const consentLoading = ref<string | null>(null)
async function loadPendingWishConsents() {
  try {
    pendingWishConsents.value = await apiFetch<PendingWishConsent[]>('/wishes/members/pending-consent')
  } catch { pendingWishConsents.value = [] }
}
async function respondWishConsent(wishId: number, accept: boolean) {
  consentLoading.value = wishId + (accept ? '_a' : '_d')
  try {
    await apiFetch(`/wishes/${wishId}/members/consent?accept=${accept}`, { method: 'POST' })
    ctx.showSnack(accept ? 'Вы приняли участие в заявке' : 'Вы отклонили участие')
    await loadPendingWishConsents()
  } catch (e: any) {
    ctx.showSnack(e?.payload?.message || e?.message || 'Не удалось обработать согласие', 'error')
  } finally {
    consentLoading.value = null
  }
}

// ── Card/table view toggle (primary "my" tab only) ──
const {
  mobile,
  viewMode,
  effectiveView,
  page: cardsPage,
  totalPages: cardsTotalPages,
  paged: pagedWishes,
} = useCardView({
  storageKey: 'wishes_view_mode',
  source: () => myWishesFiltered.value,
  pageSize: 24,
})

watch(activeTab, (v) => {
  // Выбор заявок не переносится между вкладками — список и статусы другие.
  bulk.clearSelection()
  if (v === 'my') loadWishes()
  else if (v === 'incoming') loadIncoming()
  else if (v === 'all') loadAllWishes()
  else if (v === 'waiting_funds') {
    allFilter.value = 'waiting_funds'
    loadAllWishes()
  }
})

// Deep-link: ?open={wish_id} — открыть заявку напрямую, не дожидаясь загрузки
// списков (переход из субсидии, usePlanToRequest.ts «Добавить забытое из
// субсидии»). Вызывается из трёх мест:
//  (а) onMounted — сразу, параллельно с загрузкой списков;
//  (б) watch(route.query.open) — страница уже открыта (keep-alive её не
//      деактивировал), переход сменил только query;
//  (в) usePageCache.refresh — реактивация из keep-alive с ?open= в query.
// openInFlight — защита от повторного/параллельного открытия той же заявки
// (watch и refresh могут сработать одновременно при реактивации с открытым
// query). После открытия (или неудачи) ?open= убирается из query через
// router.replace, чтобы повторная активация keep-alive не открыла карточку
// снова — остальные query-параметры сохраняются.
let openInFlight: number | null = null
async function openFromQuery() {
  const raw = route.query.open
  const openId = raw ? Number(raw) : null
  if (!openId || isNaN(openId)) return
  if (openInFlight === openId) return
  openInFlight = openId
  // catch оборачивает ТОЛЬКО fetch (невалидный/недоступный id — игнорируем
  // молча); ошибку самого onOpenEdit(wish) не глушим — так же, как обычный
  // клик по строке (onOpenEdit вызывается там без try/catch).
  let wish: Wish | null = null
  try {
    wish = await apiFetch<Wish>(`/wishes/${openId}`)
  } catch { /* невалидный id — игнорируем */ }
  try {
    if (wish?.id) onOpenEdit(wish)
  } finally {
    openInFlight = null
    const { open, ...rest } = route.query
    router.replace({ query: rest }).catch(() => {})
  }
}

watch(() => route.query.open, (v) => {
  if (v) openFromQuery()
})

onMounted(async () => {
  void openFromQuery()
  await Promise.all([
    apiFetch<Subsidy[]>('/subsidies/?scope=wishes').then(r => { ctx.subsidies.value = r }).catch(() => {}),
    apiFetch<FeoCategory[]>('/feo-categories/').then(r => { ctx.allFeoCategories.value = r }).catch(() => {}),
    apiFetch<User[]>('/users/').then(r => { ctx.users.value = r }).catch(() => {}),
    apiFetch<EventItem[]>('/events/').then(r => { ctx.events.value = r || [] }).catch(() => {}),
    apiFetch<{ all: boolean; ids: number[] }>('/users/assignable-ids')
      .then(r => { ctx.assignableAll.value = !!r.all; ctx.assignableIds.value = new Set(r.ids || []) })
      .catch(() => {}),
    ctx.isSaas.value
      ? apiFetch<typeof ctx.allOrgs.value>('/organizations/').then(r => { ctx.allOrgs.value = r || [] }).catch(() => {})
      : Promise.resolve(),
  ])
  await loadWishes()
  await loadIncoming()
  if (ctx.isManagerOrAdmin.value) {
    await loadAllWishes()
  }
  loadPendingWishConsents()
  // Открыть диалог создания если ?create=1 (редирект из /create-order или кнопки «Добавить»)
  if (route.query.create === '1') {
    onCreate()
  }
})

// keep-alive (App.vue, 2026-10-13): возврат на уже открытые Заявки — тихо
// перегружаем ту же вкладку, что уже активна (loadWishes/loadIncoming/
// loadAllWishes не выставляют блокирующий v-if — то же, что и watch(activeTab)
// чуть выше), плюс бейджи согласий, плюс deep-link ?open= (openFromQuery
// выше), если он пришёл в query к моменту реактивации.
//
// ОГРАНИЧЕНИЕ (знать при приёмке): открытый диалог заявки (WishFormDialog.vue)
// не закрывается автоматически при уходе со страницы — useWishLive внутри
// него продолжит опрашивать /wishes/{id}/approvers каждые 20с в фоне, пока
// диалог не закроют вручную или вкладку не перезагрузят. Компонент не
// экспонирует close()/isOpen наружу, а сам файл уже содержит несвязанные
// незакоммиченные правки параллельной сессии (договор заявки, 12.10.2026) —
// трогать его сейчас означало бы редактировать чужой diff. Короб для фикса:
// добавить в WishFormDialog.vue defineExpose({ closeDialog: () => { wishDialog.value = false } })
// и вызвать его здесь через onLeave, когда файл освободится.
usePageCache({
  refresh: () => {
    if (activeTab.value === 'my') loadWishes()
    else if (activeTab.value === 'incoming') loadIncoming()
    else if (activeTab.value === 'all' || activeTab.value === 'waiting_funds') loadAllWishes()
    loadPendingWishConsents()
    if (route.query.open) void openFromQuery()
  },
})
</script>

<style>
/* Владелец, 2026-08-13: «остановка заявки/закупки» — крупный алерт в красной
   рамке на всю ширину строки/карточки, а не мелкий чип. НЕ scoped (правило
   проекта — общий CSS-класс на несколько отдельных SFC: WishMyTab/WishIncomingTab/
   WishAllTab/WishFormDialog.vue после разбиения WishesView.vue на компоненты;
   scoped-стиль в одном из них не достал бы элементы в других). */
.wish-stopped-banner {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  column-gap: 10px;
  row-gap: 2px;
  width: 100%;
  border: 2px solid #d32f2f;
  background: #fdecea;
  color: #b71c1c;
  border-radius: 6px;
  padding: 6px 10px;
  margin-bottom: 6px;
}
.wish-stopped-banner__title {
  font-weight: 800;
  font-size: 0.92rem;
  letter-spacing: 0.02em;
  text-transform: uppercase;
}
.wish-stopped-banner__meta {
  font-size: 0.78rem;
  font-weight: 500;
  opacity: 0.9;
}
.wish-stopped-banner--large {
  padding: 12px 16px;
}
.wish-stopped-banner--large .wish-stopped-banner__title {
  font-size: 1.15rem;
}
.wish-stopped-banner--large .wish-stopped-banner__meta {
  font-size: 0.85rem;
}

/* Мобильный фикс (владелец, 2026-09-04, «прокручиваемых вбок таблиц быть не должно»):
   растягивает v-btn-toggle на всю ширину контейнера и переносит текст кнопок на
   вторую строку вместо обрезки за правым краем экрана (используется в
   WishFormDialog.vue). НЕ scoped по той же причине, что и .wish-stopped-banner выше. */
.mobile-toggle-wrap {
  width: 100%;
}
.mobile-toggle-wrap :deep(.v-btn) {
  flex: 1 1 0;
  height: auto !important;
  min-height: 36px;
  padding-top: 6px;
  padding-bottom: 6px;
}
.mobile-toggle-wrap :deep(.v-btn__content) {
  white-space: normal;
  text-align: center;
  line-height: 1.2;
}

/* T3: pulse highlight for items/fields missing needed_date (WishFormDialog.vue) */
@keyframes wish-date-pulse {
  0%   { box-shadow: 0 0 0 0 rgba(211, 47, 47, 0.6); outline: 2px solid rgba(211, 47, 47, 0.8); }
  40%  { box-shadow: 0 0 0 8px rgba(211, 47, 47, 0); outline: 2px solid rgba(211, 47, 47, 0.4); }
  60%  { box-shadow: 0 0 0 0 rgba(211, 47, 47, 0); outline: 2px solid rgba(211, 47, 47, 0.8); }
  100% { box-shadow: 0 0 0 0 rgba(211, 47, 47, 0); outline: 2px solid transparent; }
}
.wish-date-missing-pulse {
  animation: wish-date-pulse 1s ease-out 3;
  border-radius: 4px;
}
/* .wish-btn-blocked убран (владелец, 26.10.2026): опаловая/grayscale кнопка
   выглядела «нажимать бесполезно», хотя клик по ней вёл на подсветку
   недостающего поля (wishFeoMissingTarget.ts) — кнопка теперь всегда
   выглядит обычной активной, disabled остаётся только на время сохранения. */

/* Владелец (2026-09-16): окно «Распределение позиций по закупкам» теперь
   ВСЕГДА fullscreen (было width 95vw/max 1800 — на 27" влезало 5 колонок из
   26, «заебался переключаться») — правила размера/resize диалога и стили
   .wish-kanban-dialog-card/-cardtext переехали в сам WishKanbanDialog.vue
   (там же, где теперь единственный источник этой разметки, ПРАВИЛО №6 — не
   держать те же селекторы в двух файлах). */
</style>
