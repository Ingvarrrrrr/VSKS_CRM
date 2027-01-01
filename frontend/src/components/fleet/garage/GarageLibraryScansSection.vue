<template>
  <section class="lib-sec">
    <div class="lib-sec__head">
      <span class="lib-sec__title">
        3D-сканы (.glb)
        <span class="garage-tab__badge tabular-nums">{{ scans.length }}</span>
      </span>
      <v-btn
        v-if="canEdit"
        size="x-small"
        color="#C81D4E"
        variant="flat"
        class="text-white"
        prepend-icon="mdi-cube-scan"
        @click="$emit('open-upload')"
      >
        + Загрузить 3D-скан
      </v-btn>
    </div>

    <div class="lib-hint">
      Отсканируйте авто на телефон (Scaniverse / KIRI Engine) и загрузите <code>.glb</code> — модель станет доступна всем организациям.
    </div>

    <div v-if="activeScanId != null" class="lib-active-scan-bar">
      <div class="lib-active-scan-bar__info">
        <v-icon icon="mdi-check-decagram" size="15" color="#15803d" />
        <span>Активен скан: <strong>{{ activeScanTitle || `#${activeScanId}` }}</strong></span>
      </div>
      <v-btn
        v-if="canEdit"
        size="x-small"
        variant="outlined"
        color="default"
        :loading="applyingScanId === -1"
        @click="$emit('apply-scan', null)"
      >
        Вернуть штатную 3D-модель
      </v-btn>
    </div>

    <div v-if="!scans.length" class="lib-empty-box">
      Пользовательские 3D-сканы для этой модели ещё не загружены
    </div>

    <div v-else class="garage-list">
      <div
        v-for="s in scans"
        :key="s.id"
        class="garage-card lib-card"
        :class="{ 'lib-card--active-scan': activeScanId === s.id }"
      >
        <div class="garage-card__head">
          <span class="garage-zone-chip">
            {{ SCAN_SCOPE_LABEL[s.scan_scope] || s.scan_scope }}
          </span>
          <span v-if="s.is_draco" class="lib-draco-badge">Draco</span>
          <span class="garage-link-tag tabular-nums">
            {{ formatLibraryFileSize(s.compressed_size ?? s.original_size) }}
          </span>
          <v-spacer />
          <span v-if="activeScanId === s.id" class="lib-active-chip">Активен</span>
        </div>

        <div class="garage-card__title">{{ s.title }}</div>
        <div class="garage-card__desc">
          <span v-if="s.source_app">{{ s.source_app }}</span>
          <span v-if="s.source_app && s.uploaded_by_org_name"> · </span>
          <span v-if="s.uploaded_by_org_name">{{ s.uploaded_by_org_name }}</span>
        </div>

        <div class="garage-card__foot">
          <v-btn
            v-if="activeScanId === s.id && canEdit"
            size="x-small"
            variant="outlined"
            prepend-icon="mdi-restore"
            :loading="applyingScanId === -1"
            @click="$emit('apply-scan', null)"
          >
            Вернуть штатную 3D-модель
          </v-btn>
          <v-btn
            v-else-if="canEdit"
            size="x-small"
            color="#0F172A"
            variant="flat"
            class="text-white"
            prepend-icon="mdi-cube-outline"
            :loading="applyingScanId === s.id"
            @click="$emit('apply-scan', s.id)"
          >
            Открыть в 3D-гараже
          </v-btn>
          <v-spacer />
          <v-btn
            v-if="canEdit"
            size="x-small"
            variant="text"
            color="error"
            icon="mdi-delete-outline"
            title="Удалить 3D-скан"
            :loading="deletingScanId === s.id"
            @click="$emit('delete-scan', s)"
          />
        </div>
      </div>
    </div>
  </section>
</template>

<script setup lang="ts">
import {
  formatLibraryFileSize,
  SCAN_SCOPE_LABEL,
  type VehicleScanItem,
} from '@/composables/fleet/garageTypes'

defineProps<{
  scans: VehicleScanItem[]
  activeScanId?: number | null
  activeScanTitle?: string | null
  applyingScanId?: number | null
  deletingScanId?: number | null
  canEdit: boolean
}>()

defineEmits<{
  (e: 'open-upload'): void
  (e: 'apply-scan', scanId: number | null): void
  (e: 'delete-scan', scan: VehicleScanItem): void
}>()
</script>

<style scoped src="./garageInspector.css"></style>
<style scoped src="./garageLibrary.css"></style>
