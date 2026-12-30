<template>
  <div>
    <v-row dense>
      <v-col v-for="item in pagedCards" :key="item.id" cols="12" sm="6" lg="4">
        <v-card variant="outlined" class="h-100 d-flex flex-column" hover @click="router.push(`/orders/${item.id}/edit`)">
          <!-- Владелец, 2026-08-13: остановка закупки — крупный алерт на всю ширину карточки -->
          <PurchaseStoppedBanner v-if="item.stopped_at" class="ma-2 mb-0"
            :stopped-by-name="item.stopped_by_name" :stopped-at="item.stopped_at" :stopped-reason="item.stopped_reason" />
          <v-card-item class="pb-1">
            <template #prepend>
              <v-checkbox-btn :model-value="isOrderSelected(item)" density="compact" @click.stop @update:model-value="toggleOrderSelected(item)" />
            </template>
            <v-card-title class="text-body-2 d-flex align-center ga-2">
              <span class="font-weight-bold">{{ item.registry_number || ('#' + item.id) }}</span>
              <v-menu v-if="isAdmin && statusItems?.length">
                <template #activator="{ props: menuProps }">
                  <v-btn
                    v-bind="menuProps"
                    size="x-small"
                    :color="STATUS_COLOR[item.status] || 'grey'"
                    variant="tonal"
                    :loading="transitioning === item.id"
                    append-icon="mdi-chevron-down"
                    @click.stop
                  >
                    {{ statusLabelFor(item) }}
                  </v-btn>
                </template>
                <v-list density="compact">
                  <v-list-item
                    v-for="s in statusItems"
                    :key="s.value"
                    :title="s.label"
                    :active="item.status === s.value"
                    @click="emit('force-status', item, s.value)"
                  />
                </v-list>
              </v-menu>
              <v-chip v-else :color="STATUS_COLOR[item.status] || 'grey'" size="x-small" variant="tonal">{{ statusLabelFor(item) }}</v-chip>
            </v-card-title>
          </v-card-item>
          <v-card-text class="py-1 flex-grow-1">
            <div class="text-body-2 font-weight-medium mb-1" style="overflow-wrap:anywhere">{{ item.subject || item.item_name || '—' }}</div>
            <div class="d-flex flex-wrap ga-1 mb-2">
              <v-chip :color="purchaseTypeColor(item)" size="x-small" variant="tonal">{{ purchaseTypeLabel(item) }}</v-chip>
              <v-chip v-if="item.approval_status" :color="APPROVAL_STATUS_COLOR[item.approval_status]" size="x-small" variant="tonal">{{ APPROVAL_STATUS_LABEL[item.approval_status] }}</v-chip>
              <v-chip v-if="item.feo_excess" size="x-small" :color="feoExcessChip(item).color" variant="flat"
                :title="feoExcessChip(item).title"
              >
                <v-icon icon="mdi-alert-decagram" size="12" class="mr-1" />{{ feoExcessChip(item).text }}
              </v-chip>
              <v-chip v-if="item.feo_mismatch" size="x-small" color="amber-darken-3" variant="flat"
                :title="(item.feo_mismatch_items || []).map((mi: any) => mi.message).join(' | ')"
              >
                <v-icon icon="mdi-alert" size="12" class="mr-1" />Расхождение ФЭО
              </v-chip>
              <v-chip v-if="ceilingBadges.has(item.id)" size="x-small" :color="ceilingBlockedChip(ceilingBadges.get(item.id)).color" variant="flat"
                :title="ceilingBlockedChip(ceilingBadges.get(item.id)).title" @click.stop="openCeilingFunding(item)"
              >
                <v-icon icon="mdi-alert-octagon" size="12" class="mr-1" />{{ ceilingBlockedChip(ceilingBadges.get(item.id)).text }}
              </v-chip>
              <StatementArticleMismatchChip :mismatch="item.statement_article_mismatch" />
            </div>
            <div class="text-caption text-medium-emphasis">Контрагент</div>
            <div class="text-body-2 mb-1" style="overflow-wrap:anywhere">{{ item.contractor_name || '—' }}</div>
            <div class="text-caption text-medium-emphasis">Субсидия</div>
            <div class="text-body-2 mb-1">
              {{ item.subsidy_name || '—' }}
              <!-- «Копия субсидии для экспериментов» (план breezy-mixing-lovelace.md, Часть Б) -->
              <v-chip v-if="item.subsidy_is_sandbox" size="x-small" color="deep-purple" variant="flat" class="ml-1">копия</v-chip>
            </div>
            <div class="d-flex justify-space-between mt-2">
              <div>
                <div class="text-caption text-medium-emphasis">Сумма</div>
                <div class="text-body-1 font-weight-bold">{{ formatMoney(effectivePrice(item)) }}</div>
              </div>
              <div class="text-right">
                <div class="text-caption text-medium-emphasis">Договор</div>
                <div class="text-body-2">{{ item.contract_date ? formatDate(item.contract_date) : '—' }}</div>
              </div>
            </div>
          </v-card-text>
          <v-divider />
          <v-card-actions class="py-1" @click.stop>
            <v-btn v-if="nextStatus(item.status, item.purchase_method === 'advance')" size="x-small" :color="STATUS_COLOR[nextStatus(item.status, item.purchase_method === 'advance')!]" variant="tonal" :loading="transitioning === item.id" @click.stop="emit('transition', item)">→ {{ statusLabelFor(item, nextStatus(item.status, item.purchase_method === 'advance')!) }}</v-btn>
            <v-spacer />
            <!-- Phase 32: file badge -->
            <v-chip
              v-if="(item.files_count ?? 0) > 0"
              size="x-small" variant="tonal" color="teal"
              prepend-icon="mdi-paperclip"
              class="cursor-pointer"
              @click.stop="emit('open-files', item)"
            >{{ item.files_count }}</v-chip>
            <!-- Владелец, 2026-09-15: та же кнопка остановки/возобновления, что и в списке. -->
            <v-btn v-if="item.stopped_at" icon="mdi-play-circle-outline" variant="text" size="small" color="success"
              title="Возобновить закупку" @click.stop="emit('resume-purchase', item)" />
            <!-- Квик-план 2026-10-02 (шаг 7): та же подпись/иконка «Отказать в
                 оплате» для авансового на delivered, что и в карточке закупки
                 и в таблице — единый источник ordersLabels.ts (Правило №6). -->
            <v-tooltip v-else location="top" :text="stopButtonTooltipFor(item)">
              <template #activator="{ props: stopProps }">
                <span v-bind="stopProps">
                  <v-btn :icon="stopButtonIconFor(item)" variant="text" size="small" color="error"
                    :disabled="!canStopPurchase(item).allowed" @click.stop="emit('stop-purchase', item)" />
                </span>
              </template>
            </v-tooltip>
            <v-btn v-if="isAdmin" icon="mdi-delete" variant="text" size="small" color="error" @click.stop="emit('delete-one', item)" />
          </v-card-actions>
        </v-card>
      </v-col>
    </v-row>
    <div v-if="!pagedCards.length" class="text-center py-10">
      <v-icon icon="mdi-clipboard-text-outline" size="48" color="grey-lighten-1" class="mb-3" />
      <div class="text-medium-emphasis">Закупки не найдены</div>
    </div>
    <div v-if="cardsTotalPages > 1" class="d-flex justify-center mt-4">
      <v-pagination :model-value="cardsPage" @update:model-value="v => emit('update:cardsPage', v)" :length="cardsTotalPages" density="compact" total-visible="7" />
    </div>
  </div>
</template>

<script setup lang="ts">
import { useRouter } from 'vue-router'
import { formatMoney } from '@/utils/formatMoney'
import {
  STATUS_COLOR, APPROVAL_STATUS_COLOR, APPROVAL_STATUS_LABEL,
  effectivePrice, formatDate, statusLabelFor, purchaseTypeLabel, purchaseTypeColor,
  feoExcessChip, ceilingBlockedChip, nextStatus, canStopPurchase,
  stopButtonIconFor, stopButtonTooltipFor,
} from '@/composables/orders/ordersLabels'
import type { Purchase } from '@/composables/orders/ordersTypes'
import PurchaseStoppedBanner from '@/components/orders/PurchaseStoppedBanner.vue'
import StatementArticleMismatchChip from '@/components/orders/StatementArticleMismatchChip.vue'
import { useFundingSources } from '@/composables/subsidies/useFundingSources'

const funding = useFundingSources()
function openCeilingFunding(item: Purchase) {
  if (!item.subsidy_id) return
  funding.openFundingSources({ subsidyId: item.subsidy_id, amount: props.ceilingBadges.get(item.id) ?? null })
}

const props = defineProps<{
  pagedCards: any[]
  cardsPage: number
  cardsTotalPages: number
  // Значок потолка (владелец, 21.10.2026) — карта purchase_id -> over_amount
  // из GET /api/purchases/ceiling-badges, список закупок поле не содержит.
  ceilingBadges: Map<number, number>
  isOrderSelected: (item: any) => boolean
  toggleOrderSelected: (item: any) => void
  isAdmin: boolean
  transitioning: number | null
  statusItems?: { value: string; label: string; color: string }[]
}>()

const emit = defineEmits<{
  'update:cardsPage': [v: number]
  transition: [item: Purchase]
  'force-status': [item: Purchase, status: string]
  'delete-one': [item: Purchase]
  'open-files': [item: Purchase]
  'stop-purchase': [item: Purchase]
  'resume-purchase': [item: Purchase]
}>()

const router = useRouter()
</script>

