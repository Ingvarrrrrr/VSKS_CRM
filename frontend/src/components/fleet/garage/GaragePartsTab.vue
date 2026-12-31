<template>
  <div class="garage-inspector__body">
    <div class="garage-inspector__toolbar">
      <v-btn
        v-if="canEdit"
        size="small"
        color="#C81D4E"
        variant="flat"
        class="text-white"
        prepend-icon="mdi-link-plus"
        block
        @click="$emit('open-link-purchase')"
      >
        + Привязать закупку
      </v-btn>
      <v-text-field
        v-model="partSearch"
        density="compact"
        variant="outlined"
        hide-details
        clearable
        placeholder="Поиск запчасти или № закупки…"
        prepend-inner-icon="mdi-magnify"
        bg-color="white"
      />
    </div>

    <div v-if="!groupedPurchases.length" class="garage-empty">
      <v-icon icon="mdi-cog-outline" size="28" color="#94a3b8" />
      <span>Привязанные закупки запчастей не найдены</span>
    </div>

    <div v-else class="garage-list">
      <div
        v-for="grp in groupedPurchases"
        :key="grp.purchase_id"
        class="garage-purchase-group"
      >
        <div class="garage-purchase-head" @click="toggleGroup(grp.purchase_id)">
          <v-icon
            :icon="collapsedGroups.has(grp.purchase_id) ? 'mdi-chevron-right' : 'mdi-chevron-down'"
            size="16"
          />
          <div class="garage-purchase-head__info">
            <div class="garage-purchase-head__title">
              Закупка №{{ grp.purchase_number || grp.purchase_id }}
              <span v-if="grp.purchase_date" class="garage-purchase-head__date tabular-nums">
                от {{ formatGarageDate(grp.purchase_date) }}
              </span>
            </div>
            <div v-if="grp.purchase_subject" class="garage-purchase-head__sub">
              {{ grp.purchase_subject }}
            </div>
          </div>
          <router-link
            :to="`/orders/${grp.purchase_id}`"
            class="garage-order-link"
            title="Открыть закупку"
            @click.stop
          >
            <v-icon icon="mdi-open-in-new" size="14" />
          </router-link>
          <button
            v-if="canEdit"
            type="button"
            class="garage-order-link garage-order-unlink"
            title="Отвязать закупку от машины"
            @click.stop="onUnlink(grp)"
          >
            <v-icon icon="mdi-link-off" size="14" />
          </button>
        </div>

        <div v-if="!collapsedGroups.has(grp.purchase_id)" class="garage-parts-items">
          <div
            v-for="p in grp.items"
            :key="p.item_id"
            class="garage-part-row"
            :class="{
              'garage-card--dim': hasActiveFocus && !isPartFocused(p.item_id),
              'garage-card--focused': hasActiveFocus && isPartFocused(p.item_id),
            }"
            @mouseenter="$emit('hover', { type: 'part', id: p.item_id })"
            @mouseleave="$emit('clear-hover')"
          >
            <div class="garage-part-thumb">
              <img
                v-if="p.product_photo_url && !brokenPhotos.has(p.item_id)"
                :src="p.product_photo_url"
                :alt="p.item_name"
                @error="brokenPhotos.add(p.item_id)"
              />
              <v-icon v-else icon="mdi-car-cog" size="18" color="#94a3b8" />
            </div>

            <div class="garage-part-info">
              <div class="garage-part-name">
                {{ p.item_name }}
                <span v-if="p.item_vehicle_id != null" class="garage-item-vehicle-badge">
                  Позиция ТС
                </span>
              </div>
              <div class="garage-part-meta tabular-nums">
                <span v-if="p.category">{{ p.category }} · </span>
                <span v-if="p.quantity != null">{{ p.quantity }} {{ p.unit || 'шт' }}</span>
                <span v-if="p.unit_price != null"> × {{ formatGarageRub(p.unit_price) }}</span>
              </div>
            </div>

            <div class="garage-part-sum tabular-nums">
              {{ formatGarageRub(p.total_price) }}
            </div>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, reactive, ref } from 'vue'
import {
  formatGarageDate,
  formatGarageRub,
  type GarageHoverEntity,
  type GaragePart,
} from '@/composables/fleet/useVehicleGarage'

const props = defineProps<{
  parts: GaragePart[]
  canEdit: boolean
  hasActiveFocus: boolean
  isPartFocused: (id: number) => boolean
}>()

const emit = defineEmits<{
  (e: 'hover', entity: GarageHoverEntity): void
  (e: 'clear-hover'): void
  (e: 'open-link-purchase'): void
  (e: 'unlink-purchase', purchaseId: number): void
}>()

const partSearch = ref('')
const collapsedGroups = reactive(new Set<number>())
const brokenPhotos = reactive(new Set<number>())

function toggleGroup(purchaseId: number) {
  if (collapsedGroups.has(purchaseId)) collapsedGroups.delete(purchaseId)
  else collapsedGroups.add(purchaseId)
}

function onUnlink(grp: { purchase_id: number; purchase_number: string | null }) {
  const num = grp.purchase_number || `#${grp.purchase_id}`
  if (!window.confirm(`Отвязать закупку №${num} от этого автомобиля?`)) return
  emit('unlink-purchase', grp.purchase_id)
}

const groupedPurchases = computed(() => {
  const q = (partSearch.value || '').trim().toLowerCase()
  const groups = new Map<
    number,
    {
      purchase_id: number
      purchase_number: string | null
      purchase_date: string | null
      purchase_subject: string | null
      items: GaragePart[]
    }
  >()
  for (const part of props.parts) {
    if (q) {
      const hay = `${part.item_name} ${part.purchase_number ?? ''} ${part.purchase_subject ?? ''}`.toLowerCase()
      if (!hay.includes(q)) continue
    }
    if (!groups.has(part.purchase_id)) {
      groups.set(part.purchase_id, {
        purchase_id: part.purchase_id,
        purchase_number: part.purchase_number,
        purchase_date: part.purchase_date,
        purchase_subject: part.purchase_subject,
        items: [],
      })
    }
    groups.get(part.purchase_id)!.items.push(part)
  }
  return Array.from(groups.values())
})
</script>

<style scoped src="./garageInspector.css"></style>
<style scoped>
.garage-order-unlink {
  border: none;
  background: transparent;
  cursor: pointer;
}
.garage-order-unlink:hover {
  background: #fee2e2;
  color: #b91c1c;
}
.garage-item-vehicle-badge {
  display: inline-block;
  margin-left: 4px;
  padding: 0 5px;
  border-radius: 4px;
  background: rgba(63, 81, 181, 0.12);
  color: #3949ab;
  font-size: 10px;
  font-weight: 700;
  vertical-align: middle;
}
</style>
