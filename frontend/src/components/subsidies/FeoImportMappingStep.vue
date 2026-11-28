<template>
  <!-- Step 2: Column mapping — вынесен из FeoImportWizard.vue отдельным
       подкомпонентом (файл мастера целиком превышал 600 строк, см. задание
       волны 5a-2). Состояние — тот же singleton useFeoImport.ts, что и у
       родителя (FeoImportWizard.vue) — не копия. Сама сетка сопоставления —
       общий ImportMappingGrid.vue (план dreamy-booping-piglet.md, задача B,
       п.5): drag&drop, подсветка обязательных полей и «Не определилось»
       теперь живут в одном месте для мастера ФЭО и мастера импорта товаров,
       поведение этого шага не менялось — только рендер сетки вынесен. -->
  <!-- Выбор листа книги и строки заголовков ПОСЛЕ загрузки книги -->
  <v-row dense class="mb-3 align-start">
    <v-col cols="12" sm="7">
      <v-select
        v-model="feoImport.selectedSheet"
        :items="(feoImport.previewData?.sheets || []).map((s: any) => ({ title: `${s.name} (${s.total_rows} строк)`, value: s.name }))"
        label="Лист книги"
        variant="outlined"
        density="compact"
        prepend-inner-icon="mdi-file-table-outline"
        :hint="(feoImport.previewData?.sheets?.length || 0) > 1 ? `Всего листов в книге: ${feoImport.previewData.sheets.length}` : 'В книге 1 лист'"
        persistent-hint
        @update:model-value="onSheetSelected"
      />
    </v-col>
    <v-col cols="12" sm="5">
      <div class="d-flex ga-2 align-start">
        <v-text-field
          :model-value="feoImport.headerRow ?? ''"
          @update:model-value="(val) => { feoImport.headerRow = val ? Number(val) : null }"
          type="number"
          min="1"
          max="50"
          clearable
          density="compact"
          variant="outlined"
          label="Строка с названиями колонок"
          placeholder="Авто"
          :hint="headerRowHint"
          persistent-hint
          class="flex-grow-1"
          @keyup.enter="applyHeaderRow"
          @click:clear="() => { feoImport.headerRow = null; applyHeaderRow() }"
        />
        <v-btn
          color="primary"
          variant="tonal"
          size="small"
          height="40"
          :loading="feoImport.loading"
          @click="applyHeaderRow"
        >
          Применить
        </v-btn>
      </div>
    </v-col>
  </v-row>
  <v-select
    v-model="feoImportTargetSubsidy"
    :items="allSubsidies"
    :item-title="(s: any) => s.name + (s.is_sandbox ? ' (????? ??? ?????????????)' : '')"
    item-value="id"
    label="Субсидия назначения (для строк без столбца «Субсидия»)"
    variant="outlined" density="compact" clearable class="mb-3"
    hint="Если в файле колонка «Субсидия» пустая — все строки будут отнесены к выбранной субсидии"
    persistent-hint />

  <ImportMappingGrid
    :headers="feoCurrentHeaders"
    :sample-rows="feoCurrentSheet?.sample || []"
    :target-fields="feoTargetFields"
    :model-value="feoDragMapping"
    :ignored-columns="feoIgnoredCols"
    @update:model-value="v => feoDragMapping = v"
    @update:ignored-columns="v => feoIgnoredCols = v"
  />

  <v-alert v-if="!feoMappingValid" type="warning" density="compact" icon="mdi-alert" class="mt-3">
    Укажите столбцы «Субсидия» и «Уровень 2 / Направление»
  </v-alert>
  <!-- Владелец, 05.10.2026: блок «Факт» (красные колонки сетки выше) —
       отдельный необязательный канал, не влияет на план. -->
  <v-alert type="info" variant="tonal" density="compact" icon="mdi-information-outline" class="mt-3">
    Блок «Факт» заполняется только для строк, по которым закупка уже прошла.
    Из него система после загрузки плана предложит загрузить эти закупки.
  </v-alert>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import ImportMappingGrid from '@/components/common/ImportMappingGrid.vue'
import { useSubsidyDetailCtx } from '@/composables/subsidies/useSubsidyDetail'
import { useFeoImport } from '@/composables/subsidies/useFeoImport'

const {
  feoImport, feoImportTargetSubsidy, FEO_TARGET_FIELDS, feoDragMapping, feoIgnoredCols,
  feoCurrentSheet, feoCurrentHeaders, feoMappingValid, feoAutoMap, allSubsidies, doFeoImport,
} = useFeoImport(useSubsidyDetailCtx())

const headerRowHint = computed(() => {
  const cur = feoCurrentSheet.value ? (feoCurrentSheet.value.header_row_offset ?? 0) + 1 : feoImport.detectedHeaderRow
  if (feoImport.headerRow != null && cur != null && feoImport.headerRow !== cur) {
    return `Строка изменена на ${feoImport.headerRow} (активна ${cur}). Нажмите «Применить» или «Проверить»`
  }
  return cur ? `Сейчас строка заголовков: ${cur} (укажите другую, например 3)` : 'Оставьте пустым для автоопределения или укажите номер строки'
})

function onSheetSelected() {
  const sheet = feoCurrentSheet.value
  feoImport.detectedHeaderRow = sheet ? ((sheet.header_row_offset ?? 0) + 1) : null
  feoImport.headerRow = null
  feoAutoMap(sheet?.headers || [])
}

function applyHeaderRow() {
  void doFeoImport(true)
}

// ImportMappingGrid ожидает {key,label,required,hint}; FEO_TARGET_FIELDS хранит
// {value,title,required} — маппинг имён полей, поведение автоподбора и
// валидации не тронуто (живёт в useFeoImport.ts).
const feoTargetFields = computed(() =>
  FEO_TARGET_FIELDS.map((f: any) => ({ key: f.value, label: f.title, required: f.required, group: f.group }))
)
</script>
