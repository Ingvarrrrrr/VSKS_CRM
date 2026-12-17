<template>
  <section
    v-if="mode"
    class="fd-docs-drill"
    :class="mode === 'expired' ? 'fd-docs-drill--expired' : 'fd-docs-drill--expiring'"
  >
    <div class="fd-docs-drill__head">
      <div class="fd-docs-drill__title-wrap">
        <v-icon
          size="20"
          :icon="mode === 'expired' ? 'mdi-file-alert-outline' : 'mdi-clock-alert-outline'"
          :color="mode === 'expired' ? '#ff5b6a' : '#f6b34a'"
        />
        <span class="fd-docs-drill__title">
          {{ mode === 'expired' ? 'Срок действия документов истёк' : `Документы истекают (ближайшие ${horizon} дн.)` }}
        </span>
        <span class="fd-docs-drill__badge">
          Машин: {{ vehicles.length }} · Документов: {{ totalDocs }}
        </span>
      </div>

      <div class="fd-docs-drill__controls">
        <select
          v-if="mode === 'expiring'"
          class="fd-docs-drill__horizon"
          :value="horizon"
          @change="$emit('update:horizon', Number(($event.target as HTMLSelectElement).value))"
        >
          <option :value="7">7 дней</option>
          <option :value="14">14 дней</option>
          <option :value="30">30 дней</option>
          <option :value="60">60 дней</option>
          <option :value="90">90 дней</option>
        </select>
        <button class="fd-docs-drill__close" title="Закрыть" @click="$emit('close')">×</button>
      </div>
    </div>

    <div v-if="loading" class="fd-docs-drill__loading">
      <v-progress-circular indeterminate size="24" color="primary" />
      <span>Загрузка списка документов…</span>
    </div>

    <div v-else-if="vehicles.length === 0" class="fd-docs-drill__empty">
      <v-icon size="22" icon="mdi-check-circle-outline" color="#22c997" />
      <span>
        {{ mode === 'expired'
          ? 'Нет машин с просроченными документами'
          : `Нет машин с документами, истекающими в ближайшие ${horizon} дн.` }}
      </span>
    </div>

    <div v-else class="fd-docs-drill__list">
      <div v-for="v in vehicles" :key="v.vehicle_id" class="fd-docs-drill__item">
        <router-link :to="`/fleet/vehicles/${v.vehicle_id}`" class="fd-docs-drill__veh">
          <div class="fd-docs-drill__icon">
            <VehicleTypeIcon
              :body-type="v.body_type"
              :model-image-url="v.model_image_url"
              :size="38"
            />
          </div>
          <div class="fd-docs-drill__veh-info">
            <div class="fd-docs-drill__veh-top">
              <LicensePlate v-if="v.plate" :model-value="v.plate" size="sm" />
              <span v-else class="fd-docs-drill__no-plate">Без госномера</span>
              <span class="fd-docs-drill__model">{{ v.brand_model }}</span>
            </div>
            <div class="fd-docs-drill__meta">
              {{ [v.owner_org_name, v.location_city].filter(Boolean).join(' · ') || 'Карточка ТС' }}
            </div>
          </div>
          <span class="fd-docs-drill__open">
            Открыть
            <v-icon size="14" icon="mdi-arrow-right" />
          </span>
        </router-link>

        <div class="fd-docs-drill__docs">
          <div
            v-for="(d, idx) in v.docs"
            :key="`${d.type}-${d.expires_at}-${idx}`"
            class="fd-doc-tag"
            :class="docTagClass(d)"
          >
            <span class="fd-doc-tag__name">{{ d.label }}</span>
            <span v-if="d.number" class="fd-doc-tag__num">№ {{ d.number }}</span>
            <span class="fd-doc-tag__date">
              {{ d.status === 'expired' ? 'истёк' : 'до' }} {{ fmtDate(d.expires_at) }}
            </span>
            <span class="fd-doc-tag__days">{{ fmtDays(d) }}</span>
          </div>
        </div>
      </div>
    </div>
  </section>
</template>

<script setup lang="ts">
import LicensePlate from '@/components/vehicles/LicensePlate.vue'
import VehicleTypeIcon from '@/components/vehicles/VehicleTypeIcon.vue'
import type { DocsDrillMode, VehicleDocItem, VehicleDocsEntry } from '@/composables/fleet/dashboard/useFleetDashboardDocs'

defineProps<{
  mode: DocsDrillMode
  loading: boolean
  horizon: number
  vehicles: VehicleDocsEntry[]
  totalDocs: number
}>()

defineEmits<{
  (e: 'update:horizon', value: number): void
  (e: 'close'): void
}>()

function fmtDate(iso: string): string {
  if (!iso) return '—'
  const parts = iso.slice(0, 10).split('-')
  if (parts.length !== 3) return iso
  return `${parts[2]}.${parts[1]}.${parts[0]}`
}

function fmtDays(d: VehicleDocItem): string {
  if (d.status === 'expired') return `просрочен ${d.days_overdue} дн.`
  if (d.days_left === 0) return 'истекает сегодня'
  return `осталось ${d.days_left} дн.`
}

function docTagClass(d: VehicleDocItem): string {
  if (d.status === 'expired') return 'fd-doc-tag--alert'
  if (d.days_left <= 7) return 'fd-doc-tag--urgent'
  return 'fd-doc-tag--warn'
}
</script>

<style scoped>
.fd-docs-drill {
  background: linear-gradient(180deg, var(--panel, #141823), var(--bg-2, #0f131c));
  border: 1px solid var(--line, #222838);
  border-radius: 16px;
  padding: 16px 20px;
  margin-bottom: 22px;
}
.fd-docs-drill--expiring { border-left: 4px solid var(--warn, #f6b34a); }
.fd-docs-drill--expired  { border-left: 4px solid var(--alert, #ff5b6a); }

.fd-docs-drill__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  margin-bottom: 14px;
}
.fd-docs-drill__title-wrap {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.fd-docs-drill__title {
  font-size: 15px;
  font-weight: 700;
  color: var(--text, #e9edf5);
}
.fd-docs-drill__badge {
  font-size: 12px;
  font-weight: 600;
  padding: 3px 10px;
  border-radius: 999px;
  background: rgba(106, 166, 255, 0.14);
  color: var(--accent, #6aa6ff);
}
.fd-docs-drill__controls {
  display: flex;
  align-items: center;
  gap: 8px;
}
.fd-docs-drill__horizon {
  background: var(--panel-2, #1a1f2c);
  color: var(--text, #e9edf5);
  border: 1px solid var(--line-2, #2b3245);
  border-radius: 8px;
  padding: 5px 10px;
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
}
.fd-docs-drill__close {
  width: 28px;
  height: 28px;
  border-radius: 8px;
  border: 1px solid var(--line-2, #2b3245);
  background: transparent;
  color: var(--muted, #8a93a8);
  font-size: 18px;
  line-height: 1;
  cursor: pointer;
}
.fd-docs-drill__close:hover {
  color: var(--text, #e9edf5);
  background: var(--panel-2, #1a1f2c);
}

.fd-docs-drill__loading,
.fd-docs-drill__empty {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 10px;
  min-height: 76px;
  color: var(--muted, #8a93a8);
  font-size: 13px;
}

.fd-docs-drill__list {
  display: flex;
  flex-direction: column;
  gap: 10px;
  max-height: 460px;
  overflow-y: auto;
  padding-right: 4px;
}
.fd-docs-drill__item {
  background: var(--panel, #141823);
  border: 1px solid var(--line, #222838);
  border-radius: 12px;
  padding: 12px 14px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.fd-docs-drill__veh {
  display: flex;
  align-items: center;
  gap: 12px;
  text-decoration: none;
  color: inherit;
}
.fd-docs-drill__veh:hover .fd-docs-drill__model { color: var(--accent, #6aa6ff); }
.fd-docs-drill__icon {
  width: 44px;
  height: 36px;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}
.fd-docs-drill__veh-info {
  flex: 1;
  min-width: 0;
}
.fd-docs-drill__veh-top {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.fd-docs-drill__no-plate {
  font-size: 11px;
  font-weight: 600;
  padding: 2px 8px;
  border-radius: 6px;
  background: rgba(148, 163, 184, 0.16);
  color: var(--muted, #8a93a8);
}
.fd-docs-drill__model {
  font-weight: 700;
  font-size: 14px;
  color: var(--text, #e9edf5);
}
.fd-docs-drill__meta {
  font-size: 12px;
  color: var(--muted, #8a93a8);
  margin-top: 2px;
}
.fd-docs-drill__open {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: 12px;
  font-weight: 600;
  color: var(--accent, #6aa6ff);
  flex-shrink: 0;
}

.fd-docs-drill__docs {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
.fd-doc-tag {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 5px 10px;
  border-radius: 8px;
  font-size: 12px;
  border: 1px solid transparent;
}
.fd-doc-tag--warn {
  background: rgba(246, 179, 74, 0.12);
  border-color: rgba(246, 179, 74, 0.35);
  color: var(--text, #e9edf5);
}
.fd-doc-tag--urgent {
  background: rgba(246, 179, 74, 0.22);
  border-color: rgba(246, 179, 74, 0.65);
  color: var(--text, #e9edf5);
}
.fd-doc-tag--alert {
  background: rgba(255, 91, 106, 0.14);
  border-color: rgba(255, 91, 106, 0.45);
  color: var(--text, #e9edf5);
}
.fd-doc-tag__name { font-weight: 700; }
.fd-doc-tag__num { color: var(--muted, #8a93a8); font-family: 'JetBrains Mono', monospace; font-size: 11px; }
.fd-doc-tag__date { color: var(--muted, #8a93a8); }
.fd-doc-tag__days { font-weight: 700; }
.fd-doc-tag--warn .fd-doc-tag__days,
.fd-doc-tag--urgent .fd-doc-tag__days { color: var(--warn, #f6b34a); }
.fd-doc-tag--alert .fd-doc-tag__days { color: var(--alert, #ff5b6a); }
</style>
