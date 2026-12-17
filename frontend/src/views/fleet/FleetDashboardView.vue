<template>
  <div class="fleet-dash" :class="isDark ? 'fleet-dash--dark' : 'fleet-dash--light'">

    <!-- Topbar -->
    <div class="fleet-dash__topbar">
      <div class="fleet-dash__crumbs">
        <router-link to="/fleet" class="fleet-dash__crumb-root">Автопарк</router-link>
        <span class="fleet-dash__crumb-sep">/</span>
        <span class="fleet-dash__crumb-active">Дашборд</span>
      </div>
      <div class="fleet-dash__actions">
        <button class="fd-btn" @click="exportXlsx">
          <v-icon size="15" icon="mdi-file-excel-outline" />
          Экспорт XLSX
        </button>
        <button class="fd-btn" @click="goWaybill">
          <v-icon size="15" icon="mdi-file-document-outline" />
          Путевой лист
        </button>
        <button class="fd-btn fd-btn--primary" @click="addVehicle">
          <v-icon size="15" icon="mdi-plus" />
          Добавить ТС
        </button>
      </div>
    </div>

    <!-- KPI row (6 баров) -->
    <div class="fleet-dash__kpis">
      <KpiCard
        label="Всего в реестре"
        :value="kpiLoading ? '…' : String(kpi.total)"
        :sub="kpiLoading ? '' : 'авто, спецтехника, прицепы'"
        :bar-pct="100"
        variant="default"
        :clickable="true"
        :active="selectedFilter === 'all'"
        @click="filterAndScroll('all')"
      />
      <KpiCard
        label="В рабочем"
        :value="kpiLoading ? '…' : String(kpi.working)"
        :sub="kpiLoading ? '' : workingPct + '% парка'"
        :trend="kpiLoading ? undefined : '+' + kpi.working_delta + ' за неделю'"
        trend-type="ok"
        :bar-pct="workingPct"
        variant="ok"
        :clickable="true"
        :active="selectedFilter === 'working'"
        @click="filterAndScroll('working')"
      />
      <KpiCard
        label="В ремонте"
        :value="kpiLoading ? '…' : String(kpi.in_repair)"
        :sub="kpiLoading ? '' : repairPct + '% парка'"
        :bar-pct="repairPct"
        variant="warn"
        :clickable="true"
        :active="selectedFilter === 'in_repair'"
        @click="filterAndScroll('in_repair')"
      />
      <KpiCard
        label="Не на ходу"
        :value="kpiLoading ? '…' : String(kpi.broken)"
        :sub="kpiLoading ? '' : brokenPct + '% парка'"
        :bar-pct="brokenPct"
        variant="alert"
        :clickable="true"
        :active="selectedFilter === 'broken'"
        @click="filterAndScroll('broken')"
      />
      <KpiCard
        label="Документы истекают"
        :value="kpiLoading ? '…' : String(docsSummary.expiring_vehicles_count)"
        :sub="kpiLoading ? '' : docsExpiringSub"
        :bar-pct="null"
        variant="warn"
        :clickable="true"
        :active="selectedFilter === 'docs_expiring'"
        @click="toggleDocsDrill('expiring')"
      />
      <KpiCard
        label="Срок действия документов истёк"
        :value="kpiLoading ? '…' : String(docsSummary.expired_vehicles_count)"
        :sub="kpiLoading ? '' : docsExpiredSub"
        :bar-pct="null"
        variant="alert"
        :clickable="true"
        :active="selectedFilter === 'docs_expired'"
        @click="toggleDocsDrill('expired')"
      />
    </div>

    <!-- Drilldown: машины и список истекающих / просроченных документов -->
    <FleetDocsStatusDrill
      :mode="docsDrillMode"
      :loading="docsDrillLoading"
      :horizon="docsHorizon"
      :vehicles="docsDrillVehicles"
      :total-docs="docsDrillTotalDocs"
      @update:horizon="onDocsHorizonChange"
      @close="onCloseDocsDrill"
    />

    <!-- Two columns: Geography + Fines -->
    <div class="fleet-dash__two-col">

      <!-- LEFT: Geography stacked bars -->
      <div class="fd-panel">
        <div class="fd-panel__head">
          <span class="fd-panel__title">
            <v-icon size="16" icon="mdi-map-marker-multiple-outline" class="mr-1" />
            Состояние парка по месту нахождения
          </span>
          <span class="fd-panel__sub">{{ regions.length }} мест</span>
        </div>
        <div v-if="regionLoading" class="fd-panel__loading">
          <v-progress-circular indeterminate size="28" color="primary" />
        </div>
        <div v-else-if="regions.length === 0" class="fd-panel__empty">
          Нет данных
        </div>
        <div v-else class="fd-panel__regions">
          <div class="fd-row-total">
            <StackedRegionBar
              region="ВСЕГО"
              shtab=""
              :count="allRegionsTotalCount"
              :max-count="allRegionsTotalCount"
              :working="allRegionsBy.working"
              :in-repair="allRegionsBy.in_repair"
              :broken="allRegionsBy.broken"
              :needs-repair="allRegionsBy.needs_repair"
              :destroyed="allRegionsBy.destroyed"
              :utilized="allRegionsBy.utilized"
              :unspecified="allRegionsBy.unknown"
              @segment-click="onTotalSegmentClick"
            />
          </div>

          <div
            v-for="row in regionRows"
            :key="row.region"
            class="fd-region-row"
            :class="{ 'fd-region-row--active': selectedRegion === row.region }"
            @click="onSelectRegion(row.region)"
          >
            <StackedRegionBar
              :region="row.region"
              :shtab="row.shtab_label"
              :count="row.count"
              :max-count="regionMax"
              :working="row.by_state.working || 0"
              :in-repair="row.by_state.in_repair || 0"
              :broken="row.by_state.broken || 0"
              :needs-repair="row.by_state.needs_repair || 0"
              :destroyed="row.by_state.destroyed || 0"
              :utilized="row.by_state.utilized || 0"
              :unspecified="row.by_state.unknown || 0"
              @segment-click="onRegionSegmentClick"
            />
          </div>

          <template v-if="otherRegions.length">
            <div
              class="fd-other-header"
              :class="{ 'fd-other-header--expanded': showOtherRegions, 'fd-region-row--active': selectedRegion === OTHER_REGIONS_KEY }"
              @click="toggleOtherRegionsFilter"
            >
              <span class="fd-other-caret" @click.stop="showOtherRegions = !showOtherRegions">{{ showOtherRegions ? '▼' : '▶' }}</span>
              <StackedRegionBar
                :region="`Прочее (${otherRegions.length})`"
                :shtab="''"
                :count="otherRegionsTotalCount"
                :max-count="regionMax"
                :working="otherRegionsBy.working"
                :in-repair="otherRegionsBy.in_repair"
                :broken="otherRegionsBy.broken"
                :needs-repair="otherRegionsBy.needs_repair"
                :destroyed="otherRegionsBy.destroyed"
                :utilized="otherRegionsBy.utilized"
                :unspecified="otherRegionsBy.unknown"
                style="flex:1"
                @segment-click="onOtherAggregateSegmentClick"
              />
            </div>

            <div v-show="showOtherRegions" class="fd-other-nested">
              <div
                v-for="row in otherRegions"
                :key="row.region"
                class="fd-region-row"
                :class="{ 'fd-region-row--active': selectedRegion === row.region }"
                @click="onSelectRegion(row.region)"
              >
                <StackedRegionBar
                  :region="row.region"
                  :shtab="row.shtab_label"
                  :count="row.count"
                  :max-count="regionMax"
                  :working="row.by_state.working || 0"
                  :in-repair="row.by_state.in_repair || 0"
                  :broken="row.by_state.broken || 0"
                  :needs-repair="row.by_state.needs_repair || 0"
                  :destroyed="row.by_state.destroyed || 0"
                  :utilized="row.by_state.utilized || 0"
                  :unspecified="row.by_state.unknown || 0"
                  @segment-click="onRegionSegmentClick"
                />
              </div>
            </div>
          </template>
        </div>
        <div class="fd-panel__legend">
          <span class="fleg fleg--working">Рабочих</span>
          <span class="fleg fleg--repair">В ремонте</span>
          <span class="fleg fleg--broken">Не на ходу</span>
          <span class="fleg fleg--unspecified">Состояние не указано</span>
        </div>
      </div>

      <!-- RIGHT: Fine leaders podium -->
      <div class="fd-panel fd-panel--fines">
        <FineLeadersPodiumWidget @leader-click="onLeaderClick" />
      </div>
    </div>

    <!-- Drill-секция штрафов выбранного водителя -->
    <DriverFinesDrill
      v-if="selectedDriver"
      :driver="selectedDriver"
      @close="selectedDriver = null"
    />

    <!-- Bottom: Vehicle cards grid -->
    <div ref="cardsSection" class="fd-panel fd-panel--cards">
      <div class="fd-panel__head">
        <span class="fd-panel__title">
          <v-icon size="16" icon="mdi-car-multiple" class="mr-1" />
          Карточки ТС
          <span v-if="selectedFilter" class="fd-filter-badge" @click="clearFilterBadge">
            {{ filterLabel }} &times;
          </span>
          <span v-if="selectedRegion" class="fd-filter-badge fd-filter-badge--region" @click="selectedRegion = ''">
            {{ regionBadgeLabel }} &times;
          </span>
        </span>
        <router-link to="/fleet/vehicles" class="fd-panel__link">
          Все ТС
          <v-icon size="14" icon="mdi-arrow-right" />
        </router-link>
      </div>
      <div v-if="cardsLoading" class="fd-panel__loading">
        <v-progress-circular indeterminate size="28" color="primary" />
      </div>
      <div v-else-if="visibleCards.length === 0" class="fd-panel__empty">
        Нет транспортных средств
      </div>
      <div v-else class="fd-cards-grid">
        <VehicleCard
          v-for="v in visibleCards"
          :key="v.id"
          :vehicle="v"
        />
      </div>
    </div>

    <!-- Footer stat -->
    <div class="fleet-dash__footer">
      <span v-if="!kpiLoading">
        <b>{{ kpi.working }}</b> ТС в работе &nbsp;·&nbsp;
        <b>{{ kpi.in_repair + kpi.broken }}</b> в ремонте/неподвижны &nbsp;·&nbsp;
        <b>{{ kpiUnspecified }}</b> без указанного состояния &nbsp;·&nbsp;
        Обновлено: {{ nowStr }}
      </span>
    </div>

  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { useTheme } from 'vuetify'

import KpiCard from '@/components/fleet/KpiCard.vue'
import StackedRegionBar from '@/components/fleet/StackedRegionBar.vue'
import FleetDocsStatusDrill from '@/components/fleet/dashboard/FleetDocsStatusDrill.vue'
import FineLeadersPodiumWidget from '@/components/vehicles/FineLeadersPodiumWidget.vue'
import DriverFinesDrill from '@/components/fleet/DriverFinesDrill.vue'
import VehicleCard from '@/components/vehicles/VehicleCard.vue'
import { useFleetDashboardDocs } from '@/composables/fleet/dashboard/useFleetDashboardDocs'
import { useFleetDashRegions, OTHER_REGIONS_KEY, type RegionRow } from '@/composables/fleet/dashboard/useFleetDashRegions'
import { useFleetDashData } from '@/composables/fleet/dashboard/useFleetDashData'

const router   = useRouter()
const theme    = useTheme()
const isDark   = computed(() => theme.global.name.value === 'dark')

const regions        = ref<RegionRow[]>([])
const selectedFilter = ref('')
const selectedRegion = ref('')
const selectedDriver = ref<{ driver_key: string; driver_name: string | null; driver_kind: string } | null>(null)
const cardsSection   = ref<HTMLElement | null>(null)
const nowStr = new Date().toLocaleString('ru-RU', { day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit' })

const {
  docsSummary, docsDrillMode, docsDrillLoading, docsDrillVehicles, docsDrillTotalDocs,
  docsHorizon, docsExpiringIds, docsExpiredIds,
  loadDocsSummary, openDocsDrill, closeDocsDrill,
} = useFleetDashboardDocs()

const {
  showOtherRegions, regionRows, otherRegions, otherRegionsTotalCount,
  allRegionsTotalCount, allRegionsBy, otherRegionsBy, regionMax, regionBadgeLabel,
} = useFleetDashRegions(regions, selectedRegion)

const {
  kpiLoading, regionLoading, cardsLoading,
  kpi,
  workingPct, repairPct, brokenPct, kpiUnspecified,
  filterLabel, visibleCards,
  loadKpi, loadRegions, loadCards,
} = useFleetDashData({
  regions,
  selectedFilter,
  selectedRegion,
  otherRegions,
  docsExpiringIds,
  docsExpiredIds,
  docsHorizon,
  loadDocsSummary,
})

function onLeaderClick(payload: { key: string; name: string | null; kind: string; id: number | null }) {
  selectedDriver.value = { driver_key: payload.key, driver_name: payload.name, driver_kind: payload.kind }
}

const docsExpiringSub = computed(() => {
  const docsCnt = docsSummary.value.expiring_docs_count
  return docsCnt > 0
    ? `${docsCnt} док. в течение ${docsSummary.value.horizon_days} дн.`
    : `в течение ${docsSummary.value.horizon_days} дней`
})

const docsExpiredSub = computed(() => {
  const docsCnt = docsSummary.value.expired_docs_count
  return docsCnt > 0 ? `просрочено: ${docsCnt} док.` : 'требуют продления'
})

function toggleDocsDrill(mode: 'expiring' | 'expired') {
  const filterKey = mode === 'expiring' ? 'docs_expiring' : 'docs_expired'
  if (selectedFilter.value === filterKey && docsDrillMode.value === mode) {
    selectedFilter.value = ''
    closeDocsDrill()
    return
  }
  selectedFilter.value = filterKey
  openDocsDrill(mode)
}

function onDocsHorizonChange(days: number) {
  docsHorizon.value = days
  openDocsDrill('expiring', days)
}

function onCloseDocsDrill() {
  closeDocsDrill()
  if (selectedFilter.value === 'docs_expiring' || selectedFilter.value === 'docs_expired') {
    selectedFilter.value = ''
  }
}

function clearFilterBadge() {
  if (selectedFilter.value === 'docs_expiring' || selectedFilter.value === 'docs_expired') {
    closeDocsDrill()
  }
  selectedFilter.value = ''
}

function filterAndScroll(state: string) {
  closeDocsDrill()
  selectedFilter.value = state
}

function onSelectRegion(region: string) {
  selectedRegion.value = selectedRegion.value === region ? '' : region
  if (selectedFilter.value === 'docs_expiring' || selectedFilter.value === 'docs_expired') {
    closeDocsDrill()
  }
  selectedFilter.value = ''
}

function onRegionSegmentClick({ region, state }: { region: string; state: string }) {
  closeDocsDrill()
  selectedRegion.value = (region || '').trim()
  selectedFilter.value = state
}

function onTotalSegmentClick({ state }: { region: string; state: string }) {
  closeDocsDrill()
  selectedRegion.value = ''
  selectedFilter.value = state
}

function toggleOtherRegionsFilter() {
  closeDocsDrill()
  selectedRegion.value = (selectedRegion.value === OTHER_REGIONS_KEY ? '' : OTHER_REGIONS_KEY)
  selectedFilter.value = ''
}

function onOtherAggregateSegmentClick({ state }: { region: string; state: string }) {
  closeDocsDrill()
  selectedRegion.value = OTHER_REGIONS_KEY
  selectedFilter.value = state
}

function exportXlsx() { router.push('/fleet/vehicles?export=xlsx') }
function goWaybill()  { router.push('/fleet/waybills/new') }
function addVehicle() { router.push('/fleet/vehicles/new') }

onMounted(() => {
  loadKpi()
  loadRegions()
  loadCards()
})
</script>

<style scoped src="@/styles/fleet-dash-layout.css"></style>
