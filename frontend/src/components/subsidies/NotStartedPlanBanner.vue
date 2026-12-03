<template>
  <v-alert
    v-if="isVisible"
    type="warning"
    density="compact"
    variant="tonal"
    class="mb-3 not-started-plan-alert"
    icon="mdi-clock-alert-outline"
    @click="dialogOpen = true"
  >
    <span class="not-started-plan-alert__line">
      Запланировано, но работа не начата: <b>{{ formatCurrency(totalAmount) }}</b> — {{ itemsCount }} поз.
      <span class="text-caption ml-1">(нажмите для списка)</span>
    </span>
  </v-alert>

  <NotStartedPlanDialog v-model="dialogOpen" />

  <AppendToPurchaseDialog
    :model-value="appendDlg.open.value"
    :subsidy-id="ctx.selectedId.value"
    :items="appendDlg.items.value"
    :skipped-count="appendDlg.skippedCount.value"
    @update:model-value="appendDlg.setOpen($event)"
    @appended="onAppended"
  />
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { formatCurrency } from '@/composables/subsidies/format'
import { useSubsidyDetailCtx } from '@/composables/subsidies/useSubsidyDetail'
import { useNotStartedPlan } from '@/composables/subsidies/useNotStartedPlan'
import { useAppendToPurchaseDialog } from '@/composables/subsidies/useAppendToPurchaseDialog'
import { useFeoLevel5Api } from '@/composables/subsidies/useFeoLevel5'
import { notifyFeoPlanChanged } from '@/composables/subsidies/feoPlanChangeBus'
import NotStartedPlanDialog from '@/components/subsidies/NotStartedPlanDialog.vue'
import AppendToPurchaseDialog from '@/components/subsidies/AppendToPurchaseDialog.vue'

const ctx = useSubsidyDetailCtx()
const notStarted = useNotStartedPlan()
const appendDlg = useAppendToPurchaseDialog()
const feoLevel5 = useFeoLevel5Api()

const dialogOpen = ref(false)

watch(() => ctx.selectedId.value, (id) => {
  dialogOpen.value = false
  void notStarted.load(id)
}, { immediate: true })

const totalAmount = computed(() => Number(notStarted.data.value?.total_amount ?? 0))
const itemsCount = computed(() => Number(notStarted.data.value?.items_count ?? 0))
const isVisible = computed(() => totalAmount.value > 0.5 || itemsCount.value > 0)

async function onAppended() {
  if (appendDlg.fromBulkSelection.value) {
    feoLevel5.clearAllPlannedSelection()
  }
  const sid = ctx.selectedId.value
  if (sid != null) {
    await Promise.all([
      ctx.loadFeo(sid),
      ctx.silentRefreshSubsidies(),
    ])
    notifyFeoPlanChanged()
  }
}
</script>

<style scoped>
.not-started-plan-alert {
  cursor: pointer;
}
.not-started-plan-alert__line {
  font-size: 13px;
}
</style>
