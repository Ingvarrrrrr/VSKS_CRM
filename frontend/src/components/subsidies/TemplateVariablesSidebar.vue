<template>
  <div class="vars-sidebar d-flex flex-column h-100">
    <!-- Quick shortcuts for advance reports / receipts -->
    <div class="pa-2 border-b bg-grey-lighten-5">
      <div class="text-caption font-weight-bold text-medium-emphasis mb-1">
        Быстрая вставка чеков
      </div>
      <div class="d-flex gap-1">
        <v-btn
          size="x-small"
          variant="tonal"
          color="deep-purple"
          prepend-icon="mdi-table-column"
          class="flex-1-1 text-none"
          title="Вставить {{ receipts_table }}"
          @mousedown.prevent
          @click="emit('insert', '{{ receipts_table }}')"
        >
          Чеки в 2 ряда
        </v-btn>
        <v-btn
          size="x-small"
          variant="tonal"
          color="teal"
          prepend-icon="mdi-format-list-bulleted"
          class="flex-1-1 text-none"
          title="Вставить {{ receipts_list }}"
          @mousedown.prevent
          @click="emit('insert', '{{ receipts_list }}')"
        >
          Чеки подряд
        </v-btn>
      </div>
    </div>

    <!-- Search & Section Chips -->
    <div class="pa-2 border-b">
      <v-text-field
        v-model="search"
        prepend-inner-icon="mdi-magnify"
        placeholder="Поиск по описанию или {{тегу}}..."
        density="compact"
        variant="outlined"
        hide-details
        clearable
        class="mb-2"
      />
      <v-chip-group v-model="sectionFilter" mandatory column class="py-0">
        <v-chip value="all" size="x-small" filter variant="tonal">Все</v-chip>
        <v-chip value="customer" size="x-small" filter variant="tonal" color="indigo">Заказчик</v-chip>
        <v-chip value="contractor" size="x-small" filter variant="tonal" color="teal">Подрядчик</v-chip>
        <v-chip value="purchase" size="x-small" filter variant="tonal" color="deep-purple">Закупка</v-chip>
        <v-chip value="receipts" size="x-small" filter variant="tonal" color="amber-darken-3">Чеки</v-chip>
      </v-chip-group>
    </div>

    <!-- Variables List -->
    <div class="vars-list flex-grow-1 overflow-y-auto px-2 py-1">
      <div v-if="!groupedVars.length" class="text-caption text-medium-emphasis pa-3 text-center">
        Переменные не найдены
      </div>

      <div v-for="group in groupedVars" :key="group.title" class="mb-3">
        <div class="text-overline font-weight-bold text-medium-emphasis px-1 pt-1" style="line-height: 1.3;">
          {{ group.title }}
        </div>
        <div
          v-for="(item, idx) in group.items"
          :key="item.var + idx"
          class="var-item rounded px-2 py-1 my-1 cursor-pointer"
          :title="`Нажмите, чтобы вставить ${item.var}`"
          @mousedown.prevent
          @click="emit('insert', item.var)"
        >
          <div class="d-flex align-center justify-space-between gap-1">
            <code class="var-code text-caption font-weight-bold">{{ item.var }}</code>
            <v-icon icon="mdi-plus-circle-outline" size="14" class="var-add-icon text-primary flex-shrink-0" />
          </div>
          <div class="text-caption text-high-emphasis mt-0.5" style="line-height: 1.25;">
            {{ item.description }}
          </div>
          <div v-if="item.example_result" class="text-caption text-medium-emphasis text-truncate" style="font-size: 11px !important;">
            Пример: {{ item.example_result }}
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useSubsidyTemplates, type TemplateVar } from '@/composables/subsidies/useSubsidyTemplates'

type SectionFilter = 'all' | 'customer' | 'contractor' | 'purchase' | 'receipts'

const emit = defineEmits<{
  (e: 'insert', variableTag: string): void
}>()

const { templateVars, loadTemplateVars } = useSubsidyTemplates()

const search = ref('')
const sectionFilter = ref<SectionFilter>('all')

onMounted(() => {
  if (!templateVars.value.length) {
    void loadTemplateVars()
  }
})

function matchesSection(item: TemplateVar, filter: SectionFilter): boolean {
  if (filter === 'all') return true
  const sec = (item.section || '').toUpperCase()
  const v = item.var.toLowerCase()

  if (filter === 'customer') {
    return v.includes('customer') || v.includes('chief_accountant') || sec.includes('ЗАКАЗЧИК') || sec.includes('БУХГАЛТЕР')
  }
  if (filter === 'contractor') {
    return v.includes('contractor') || sec.includes('ПОДРЯДЧИК')
  }
  if (filter === 'receipts') {
    return sec.includes('ЧЕК') || v.includes('receipt') || v === '{{contractors_list}}'
  }
  // purchase
  return (
    sec.includes('ЗАКУПК') ||
    sec.includes('СУБСИДИ') ||
    sec.includes('ДОГОВОР') ||
    sec.includes('ПОЗИЦИ') ||
    sec.includes('ФИНАНС') ||
    sec.includes('НДС') ||
    sec.includes('АКТ') ||
    sec.includes('ПЛАТЁЖ') ||
    sec.includes('КОМИССИ') ||
    sec.includes('СРОК') ||
    sec.includes('МЕСТО') ||
    v.includes('purchase') ||
    v.includes('subject') ||
    v.includes('nmcd') ||
    v.includes('price')
  )
}

const groupedVars = computed(() => {
  const q = search.value.trim().toLowerCase()
  const filtered = templateVars.value.filter((item) => {
    if (!item.var) return false
    if (!matchesSection(item, sectionFilter.value)) return false
    if (!q) return true
    return (
      item.var.toLowerCase().includes(q) ||
      (item.description || '').toLowerCase().includes(q) ||
      (item.section || '').toLowerCase().includes(q) ||
      (item.example_result || '').toLowerCase().includes(q)
    )
  })

  const groups: Array<{ title: string; items: TemplateVar[] }> = []
  const byTitle = new Map<string, TemplateVar[]>()
  for (const item of filtered) {
    const title = item.section || 'Общие'
    let list = byTitle.get(title)
    if (!list) {
      list = []
      byTitle.set(title, list)
      groups.push({ title, items: list })
    }
    list.push(item)
  }
  return groups
})
</script>

<style scoped>
.vars-sidebar {
  background: #ffffff;
  border-right: 1px solid rgba(0, 0, 0, 0.12);
  min-height: 0;
}
.var-item {
  border: 1px solid rgba(0, 0, 0, 0.08);
  background: #fafafa;
  transition: background-color 0.12s ease, border-color 0.12s ease;
}
.var-item:hover {
  background: #ede7f6;
  border-color: rgba(98, 0, 234, 0.35);
}
.var-code {
  color: #4527a0;
  background: rgba(98, 0, 234, 0.08);
  padding: 1px 4px;
  border-radius: 3px;
  word-break: break-all;
}
.var-add-icon {
  opacity: 0.45;
  transition: opacity 0.12s ease;
}
.var-item:hover .var-add-icon {
  opacity: 1;
}
</style>
