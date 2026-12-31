<template>
  <div class="garage-shell" :class="{ 'garage-shell--fullscreen': isFullscreen }">
    <!-- Состояние загрузки / ошибки -->
    <div v-if="loading" class="fm-garage-state">
      <v-progress-circular indeterminate color="#C81D4E" size="48" width="4" />
      <span class="fm-garage-state__text">Подготовка 3D-шоурума…</span>
    </div>

    <div v-else-if="error" class="fm-garage-state">
      <v-icon icon="mdi-alert-circle-outline" size="44" color="#C81D4E" />
      <div class="text-subtitle-1 font-weight-bold">{{ error }}</div>
      <v-btn color="#0F172A" variant="flat" class="text-white" @click="goBackToCard">
        ← Карточка авто
      </v-btn>
    </div>

    <!-- 3D-сцена лофт-шоурума Forza Motorsport 3 -->
    <template v-else-if="garage">
      <div class="fm-garage-stage">
        <GarageViewport3D
          ref="viewportRef"
          :defects="garage.defects"
          :projected-pins="projectedPins"
          :loading-model="loadingModel"
          :model-error="modelError"
          :is-placing-defect="isPlacingDefect"
          :has-active-focus="hasActiveFocus"
          :is-defect-focused="isDefectFocused"
          @select-defect="onSelectPinDefect"
          @hover-defect="id => setHover({ type: 'defect', id })"
          @clear-hover="clearHover"
          @cancel-placing="isPlacingDefect = false"
        />
      </div>

      <!-- Левая колонка меню (1-в-1 Forza Motorsport 3) + возврат и fullscreen -->
      <GarageLeftMenu
        :active-section="activeSection"
        :owner-org-name="garage.vehicle.owner_org_name"
        :vehicle-title="vehicleTitle"
        :vehicle-plate="garage.vehicle.plate"
        :is-fullscreen="isFullscreen"
        :defects-count="garage.defects.length"
        :models-count="garage.catalog_3d.length"
        :repairs-count="garage.repairs.length"
        :parts-count="garage.parts.length"
        @select="onSelectSection"
        @toggle-fullscreen="toggleFullscreen"
      />

      <!-- Выдвижная правая стеклянная панель (скрыта в режиме «ОСМОТР 360°») -->
      <transition name="fm-slide-right">
        <GarageSideInspector
          v-if="activeSection !== 'overview'"
          :active-tab="activeSection"
          :defects="garage.defects"
          :repairs="garage.repairs"
          :parts="garage.parts"
          :catalog-3d="garage.catalog_3d"
          :paint-color="garage.vehicle.paint_color"
          :paint-finish="garage.vehicle.paint_finish"
          :current-model-id="garage.vehicle.model_3d_id"
          :is-model-override="garage.vehicle.model_3d_is_override"
          :saving-paint="savingPaint"
          :saving-model="savingModel"
          :can-edit="canEdit"
          :is-placing-defect="isPlacingDefect"
          :has-active-focus="hasActiveFocus"
          :is-defect-focused="isDefectFocused"
          :is-repair-focused="isRepairFocused"
          :is-part-focused="isPartFocused"
          :uploading-repair-id="uploadingRepairId"
          :downloading-att-id="downloadingAttId"
          @update:active-tab="tab => (activeSection = tab)"
          @close="activeSection = 'overview'"
          @toggle-placing="toggleDefectPlacing"
          @focus-defect="onFocusDefect"
          @edit-defect="onEditDefect"
          @delete-defect="onDeleteDefect"
          @change-defect-status="onQuickStatusChange"
          @hover="setHover"
          @clear-hover="clearHover"
          @preview-paint="(c, f) => setPaint(c, f)"
          @save-paint="onSavePaint"
          @select-model="onModelSelect"
          @open-link-purchase="onOpenLinkPurchase"
          @unlink-purchase="onUnlinkPurchase"
          @upload-attachment="onUploadRepairAttachment"
          @download-attachment="onDownloadRepairAttachment"
        />
      </transition>

      <!-- Нижний правый фирменный бейдж авто + кнопки пресетов камеры -->
      <GarageVehicleBadge
        :vehicle="garage.vehicle"
        :embedded="!isFullscreen"
        @camera-preset="setCameraPreset"
      />

      <!-- Нижняя статус-строка Forza Motorsport 3 -->
      <GarageBottomBar
        :owner-org-name="garage.vehicle.owner_org_name"
        :odometer-km="garage.vehicle.current_odometer_km"
        :last-to-mileage-km="garage.vehicle.last_to_mileage_km"
        :next-to-km="garage.vehicle.next_to_km"
        :summary="garage.summary"
        :is-placing-defect="isPlacingDefect"
        :is-fullscreen="isFullscreen"
        @toggle-placing="toggleDefectPlacing"
        @exit="goBackToCard"
      />

      <GarageDefectDialog
        v-model="defectDialogOpen"
        :editing-defect="editingDefect"
        :repairs="garage.repairs"
        :parts="garage.parts"
        :saving="savingDefect"
        @save="onSaveDefect"
      />

      <GarageLinkPurchaseDialog
        v-model="linkPurchaseDialogOpen"
        :repairs="garage.repairs"
        :default-create-repair="linkDialogCreateRepair"
        :search-fn="q => searchLinkablePurchases(vehicleId, q)"
        :saving="linkingPurchase"
        @link="onLinkPurchase"
      />
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useAuthStore } from '@/stores/auth'
import { useToast } from '@/composables/useToast'
import type { PaintFinish } from '@/composables/fleet/garagePaint'
import {
  useVehicleGarage,
  type DefectSeverity,
  type DefectStatus,
  type GarageDefect,
  type GarageLinkPurchasePayload,
  type GarageRepairAttachment,
} from '@/composables/fleet/useVehicleGarage'
import {
  useGarageThreeScene,
  type PlacedDefectCoords,
} from '@/composables/fleet/useGarageThreeScene'
import GarageViewport3D from '@/components/fleet/garage/GarageViewport3D.vue'
import GarageLeftMenu, { type GarageSectionId } from '@/components/fleet/garage/GarageLeftMenu.vue'
import GarageSideInspector, {
  type InspectorTab,
} from '@/components/fleet/garage/GarageSideInspector.vue'
import GarageVehicleBadge from '@/components/fleet/garage/GarageVehicleBadge.vue'
import GarageDefectDialog from '@/components/fleet/garage/GarageDefectDialog.vue'
import GarageLinkPurchaseDialog from '@/components/fleet/garage/GarageLinkPurchaseDialog.vue'
import GarageBottomBar from '@/components/fleet/garage/GarageBottomBar.vue'

const route = useRoute()
const router = useRouter()
const authStore = useAuthStore()
const { success: toastSuccess, error: toastError } = useToast()

const vehicleId = computed(() => Number(route.params.id) || 0)

const canEdit = computed(() => {
  const role =
    (authStore as any).user?.role || (authStore as any).role || localStorage.getItem('user_role')
  if (['admin', 'superadmin', 'account_owner'].includes(role)) return true
  return authStore.hasAction?.('vehicle.edit') ?? false
})

const {
  garage,
  loading,
  savingModel,
  savingPaint,
  savingDefect,
  linkingPurchase,
  uploadingRepairId,
  downloadingAttId,
  error,
  hasActiveFocus,
  setHover,
  clearHover,
  isDefectFocused,
  isRepairFocused,
  isPartFocused,
  loadGarage,
  updateModel3D,
  updatePaint,
  createDefect,
  updateDefect,
  deleteDefect,
  searchLinkablePurchases,
  linkPurchase,
  unlinkPurchase,
  uploadRepairAttachment,
  downloadRepairAttachment,
} = useVehicleGarage()

const viewportRef = ref<InstanceType<typeof GarageViewport3D> | null>(null)
const containerRef = computed(() => viewportRef.value?.containerRef ?? null)
const canvasRef = computed(() => viewportRef.value?.canvasRef ?? null)
const defectsList = computed(() => garage.value?.defects ?? [])

const activeSection = ref<'overview' | InspectorTab>('overview')
const inspectorOpen = computed(() => activeSection.value !== 'overview')
const isFullscreen = ref(false)
const isPlacingDefect = ref(false)
const defectDialogOpen = ref(false)
const editingDefect = ref<GarageDefect | null>(null)
const pendingCoords = ref<PlacedDefectCoords | null>(null)
const linkPurchaseDialogOpen = ref(false)
const linkDialogCreateRepair = ref(false)

const vehicleTitle = computed(() => {
  const v = garage.value?.vehicle
  if (!v) return ''
  return [v.year_of_manufacture, v.brand, v.model].filter(Boolean).join(' ')
})

function toggleFullscreen() {
  isFullscreen.value = !isFullscreen.value
}

function onPlacedOnMesh(coords: PlacedDefectCoords) {
  isPlacingDefect.value = false
  editingDefect.value = null
  pendingCoords.value = coords
  defectDialogOpen.value = true
}

const {
  loadingModel,
  modelError,
  projectedPins,
  loadModel,
  setCameraPreset,
  setPaint,
  focusOnPoint,
} = useGarageThreeScene({
  containerRef,
  canvasRef,
  defects: defectsList,
  isPlacingDefect,
  inspectorOpen,
  onPlaceDefect: onPlacedOnMesh,
})

function goBackToCard() {
  router.push(`/fleet/vehicles/${vehicleId.value}`)
}

function onSelectSection(section: GarageSectionId) {
  if (section === 'exit') {
    goBackToCard()
    return
  }
  activeSection.value = section
}

function toggleDefectPlacing() {
  if (!canEdit.value) return
  isPlacingDefect.value = !isPlacingDefect.value
}

async function initGarage() {
  if (!vehicleId.value) return
  activeSection.value = 'overview'
  isPlacingDefect.value = false
  await loadGarage(vehicleId.value)
  await nextTick()
  if (garage.value?.vehicle) {
    setPaint(garage.value.vehicle.paint_color ?? null, garage.value.vehicle.paint_finish || 'gloss')
    if (garage.value.vehicle.model_3d_url) {
      await loadModel(garage.value.vehicle.model_3d_url)
    }
  }
}

async function onModelSelect(model3dId: string | null) {
  if (!vehicleId.value) return
  const res = await updateModel3D(vehicleId.value, model3dId)
  if (res?.model_3d_url) {
    await loadModel(res.model_3d_url)
  }
}

async function onSavePaint(color: string | null, finish: PaintFinish) {
  if (!vehicleId.value) return
  setPaint(color, finish)
  await updatePaint(vehicleId.value, color, finish)
}

function onFocusDefect(defect: GarageDefect) {
  focusOnPoint(defect.pos_x, defect.pos_y, defect.pos_z)
}

function onSelectPinDefect(defect: GarageDefect) {
  focusOnPoint(defect.pos_x, defect.pos_y, defect.pos_z)
  if (canEdit.value) {
    editingDefect.value = defect
    pendingCoords.value = null
    defectDialogOpen.value = true
  }
}

function onEditDefect(defect: GarageDefect) {
  editingDefect.value = defect
  pendingCoords.value = null
  defectDialogOpen.value = true
}

async function onQuickStatusChange(defect: GarageDefect, status: DefectStatus) {
  if (!vehicleId.value) return
  await updateDefect(vehicleId.value, defect.id, { status })
}

async function onDeleteDefect(defect: GarageDefect) {
  if (!vehicleId.value) return
  await deleteDefect(vehicleId.value, defect.id)
}

async function onSaveDefect(payload: {
  title: string
  comment: string | null
  zone: string | null
  severity: DefectSeverity
  status: DefectStatus
  linked_repair_id: number | null
  linked_purchase_item_id: number | null
}) {
  if (!vehicleId.value) return
  if (editingDefect.value) {
    await updateDefect(vehicleId.value, editingDefect.value.id, payload)
  } else if (pendingCoords.value) {
    await createDefect(vehicleId.value, {
      ...payload,
      ...pendingCoords.value,
    })
  }
  defectDialogOpen.value = false
  editingDefect.value = null
  pendingCoords.value = null
}

function onOpenLinkPurchase(defaultCreateRepair: boolean) {
  linkDialogCreateRepair.value = defaultCreateRepair
  linkPurchaseDialogOpen.value = true
}

async function onLinkPurchase(payload: GarageLinkPurchasePayload) {
  if (!vehicleId.value) return
  try {
    await linkPurchase(vehicleId.value, payload)
    linkPurchaseDialogOpen.value = false
    toastSuccess('Закупка привязана к автомобилю')
  } catch (e: any) {
    toastError(e?.detail || e?.message || 'Не удалось привязать закупку')
  }
}

async function onUnlinkPurchase(purchaseId: number) {
  if (!vehicleId.value) return
  try {
    await unlinkPurchase(vehicleId.value, purchaseId)
    toastSuccess('Закупка отвязана от автомобиля')
  } catch (e: any) {
    toastError(e?.detail || e?.message || 'Не удалось отвязать закупку')
  }
}

async function onUploadRepairAttachment(repairId: number, kind: string, file: File) {
  if (!vehicleId.value) return
  try {
    await uploadRepairAttachment(vehicleId.value, repairId, kind, file)
    toastSuccess(`Файл «${file.name}» прикреплён`)
  } catch (e: any) {
    toastError(e?.detail || e?.message || 'Не удалось загрузить файл')
  }
}

async function onDownloadRepairAttachment(att: GarageRepairAttachment) {
  try {
    await downloadRepairAttachment(att)
  } catch (e: any) {
    toastError(e?.message || 'Не удалось открыть файл')
  }
}

function onKeyDown(ev: KeyboardEvent) {
  if (ev.key !== 'Escape') return
  if (linkPurchaseDialogOpen.value) {
    linkPurchaseDialogOpen.value = false
    return
  }
  if (defectDialogOpen.value) {
    defectDialogOpen.value = false
    return
  }
  if (isPlacingDefect.value) {
    isPlacingDefect.value = false
    return
  }
  if (activeSection.value !== 'overview') {
    activeSection.value = 'overview'
    return
  }
  if (isFullscreen.value) {
    isFullscreen.value = false
    return
  }
  goBackToCard()
}

onMounted(() => {
  window.addEventListener('keydown', onKeyDown)
  initGarage()
})
onBeforeUnmount(() => {
  window.removeEventListener('keydown', onKeyDown)
})
watch(vehicleId, initGarage)
</script>

<style scoped>
.garage-shell {
  position: relative;
  width: 100%;
  height: calc(100vh - var(--v-layout-top, 48px) - var(--gala-safe-top, 0px));
  min-height: 620px;
  overflow: hidden;
  background: #e6ecf3;
  color: #0f172a;
}

.garage-shell--fullscreen {
  position: fixed;
  inset: 0;
  z-index: 2400;
  width: 100vw;
  height: 100vh;
  min-height: 0;
}

@media (max-width: 959.98px) {
  .garage-shell:not(.garage-shell--fullscreen) {
    height: calc(100vh - var(--v-layout-top, 48px) - var(--gala-safe-top, 0px) - 60px - env(safe-area-inset-bottom, 0px));
    min-height: 480px;
  }
}

.fm-garage-stage {
  position: absolute;
  inset: 0;
}

.fm-garage-state {
  position: absolute;
  inset: 0;
  z-index: 30;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 14px;
  background: #e6ecf3;
}

.fm-garage-state__text {
  font-size: 14px;
  font-weight: 700;
  letter-spacing: 0.4px;
  color: #334155;
}

.fm-slide-right-enter-active,
.fm-slide-right-leave-active {
  transition: transform 0.22s ease, opacity 0.22s ease;
}
.fm-slide-right-enter-from,
.fm-slide-right-leave-to {
  transform: translateX(24px);
  opacity: 0;
}
</style>
