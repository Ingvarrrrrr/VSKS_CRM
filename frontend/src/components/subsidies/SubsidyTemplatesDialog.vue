<template>
  <!-- ── Templates Dialog (multi-type) ── -->
  <v-dialog v-model="showTemplateDialog" max-width="1200" scrollable :fullscreen="mobile">
    <v-card class="dialog-card">
      <v-card-title class="dialog-title">
        <v-icon icon="mdi-file-document-multiple-outline" color="indigo" class="mr-2" />
        Шаблоны документов
        <v-btn icon="mdi-close" variant="text" size="small" class="ml-auto" @click="showTemplateDialog = false" />
      </v-card-title>
      <v-divider />
      <v-card-text class="pt-3">
        <div class="text-caption text-medium-emphasis mb-3">{{ templateSubsidy?.name }}</div>
        <v-alert type="info" variant="tonal" density="compact" class="mb-4" text="Скачайте текущий шаблон (в нём уже расставлены переменные), отредактируйте в Word и загрузите обратно — он будет использоваться для этой субсидии вместо глобального. Список переменных с примерами — ниже, полное руководство — кнопка внизу." />

        <v-list density="compact">
          <v-list-item v-for="t in subsidyTemplatesList" :key="t.doc_type" class="px-0 mb-2">
            <template #prepend>
              <v-icon :color="t.has_custom ? 'green' : 'grey'" class="mr-2">
                {{ t.has_custom ? 'mdi-check-circle' : 'mdi-circle-outline' }}
              </v-icon>
            </template>
            <template #title>
              <span class="text-body-2 font-weight-medium">{{ t.label }}</span>
              <v-chip v-if="t.has_custom" size="x-small" color="green" variant="tonal" class="ml-2">свой</v-chip>
              <v-chip v-else-if="t.has_global" size="x-small" color="grey" variant="tonal" class="ml-2">глобальный</v-chip>
              <v-chip v-else size="x-small" color="warning" variant="tonal" class="ml-2">нет шаблона</v-chip>
              <v-tooltip v-if="t.has_custom && t.render_ok === false" location="top"
                text="Шаблон содержит синтаксическую ошибку docxtpl. Загрузите исправленную версию.">
                <template #activator="{ props: tipProps }">
                  <v-chip v-bind="tipProps" size="x-small" variant="flat" prepend-icon="mdi-alert"
                    class="ml-2" style="background-color:#fb923c; color:white; cursor:default">
                    Шаблон не работает
                  </v-chip>
                </template>
              </v-tooltip>
            </template>
            <template #append>
              <div class="d-flex align-center gap-1">
                <v-tooltip text="Открыть конструктор и предпросмотр шаблона" location="top">
                  <template #activator="{ props: builderTip }">
                    <v-btn
                      v-bind="builderTip"
                      size="small"
                      variant="tonal"
                      color="deep-purple"
                      prepend-icon="mdi-file-document-edit-outline"
                      class="mr-1 text-none"
                      @click="openBuilder(t.doc_type)"
                    >
                      Конструктор
                    </v-btn>
                  </template>
                </v-tooltip>
                <v-btn
                  v-if="t.has_custom || t.has_global"
                  icon="mdi-download" variant="text" size="small" color="indigo"
                  title="Скачать текущий шаблон"
                  @click="downloadSubsidyTemplate(t.doc_type)"
                />
                <v-btn
                  icon="mdi-upload" variant="text" size="small" color="primary"
                  title="Загрузить свой шаблон"
                  @click="triggerTemplateUpload(t.doc_type)"
                />
                <v-btn
                  v-if="t.has_custom"
                  icon="mdi-delete-outline" variant="text" size="small" color="error"
                  title="Удалить — вернётся к глобальному"
                  @click="deleteSubsidyTemplate(t.doc_type)"
                />
              </div>
            </template>
          </v-list-item>
        </v-list>

        <!-- Template variables reference panel -->
        <v-expansion-panels variant="accordion" class="mt-3">
          <v-expansion-panel title="Доступные переменные шаблона">
            <template #text>
              <div class="d-flex flex-wrap align-center justify-space-between gap-2 mb-2">
                <v-text-field
                  v-model="varsSearch"
                  prepend-inner-icon="mdi-magnify"
                  label="Поиск по переменной, описанию или примеру..."
                  density="compact"
                  hide-details
                  clearable
                  style="min-width: 300px; max-width: 450px;"
                />
                <v-chip-group v-model="varsSectionFilter" mandatory selected-class="font-weight-bold" class="py-0">
                  <v-chip value="all" size="small" filter variant="tonal">Все</v-chip>
                  <v-chip value="customer" size="small" filter variant="tonal" color="indigo">Заказчик</v-chip>
                  <v-chip value="contractor" size="small" filter variant="tonal" color="teal">Подрядчик</v-chip>
                  <v-chip value="finance" size="small" filter variant="tonal" color="deep-purple">Финансы и НДС</v-chip>
                </v-chip-group>
              </div>
              <v-data-table
                v-resizable-columns="'subsidies-template-vars'"
                :headers="[
                  { title: 'Раздел', key: 'section', width: '150px' },
                  { title: 'Переменная (кликните для копирования)', key: 'var', width: '310px', minWidth: '290px' },
                  { title: 'Описание', key: 'description' },
                  { title: 'Пример записи в шаблоне', key: 'example_template', width: '20%' },
                  { title: 'Что получится', key: 'example_result', width: '18%' },
                ]"
                :items="filteredVars"
                density="compact"
                :items-per-page="-1"
                hide-default-footer
                class="text-caption"
              >
                <template #item.section="{ item }">
                  <v-chip
                    v-if="(item.section || '').toUpperCase().includes('ЗАКАЗЧИК') || (item.section || '').toUpperCase().includes('БУХГАЛТЕР')"
                    size="x-small"
                    color="indigo"
                    variant="tonal"
                  >
                    Заказчик
                  </v-chip>
                  <v-chip
                    v-else-if="(item.section || '').toUpperCase().includes('ПОДРЯДЧИК')"
                    size="x-small"
                    color="teal"
                    variant="tonal"
                  >
                    Подрядчик
                  </v-chip>
                  <span v-else class="text-caption text-medium-emphasis">{{ item.section || '—' }}</span>
                </template>
                <template #item.var="{ item }">
                  <div
                    class="d-flex align-center gap-1 cursor-pointer"
                    style="white-space: nowrap; min-width: 280px;"
                    title="Нажмите, чтобы скопировать {{переменную}}"
                    @click="copyVar(item.var)"
                  >
                    <v-tooltip :text="'Нажмите, чтобы скопировать ' + item.var" location="top">
                      <template #activator="{ props: tProps }">
                        <code
                          class="text-caption px-1 rounded"
                          style="display: inline-block; cursor: pointer; user-select: all; font-weight: 600; background-color: rgba(98, 0, 234, 0.08);"
                          v-bind="tProps"
                        >{{ item.var }}</code>
                      </template>
                    </v-tooltip>
                    <v-btn
                      icon size="x-small" variant="text"
                      :title="'Копировать ' + item.var"
                      @click.stop="copyVar(item.var)"
                    >
                      <v-icon size="x-small">mdi-content-copy</v-icon>
                    </v-btn>
                  </div>
                </template>
                <template #item.example_template="{ item }">
                  <code class="text-caption">{{ item.example_template }}</code>
                </template>
              </v-data-table>
            </template>
          </v-expansion-panel>
        </v-expansion-panels>

        <!-- Hidden file input for template upload -->
        <input ref="templateFileInputRef" type="file" accept=".docx" style="display:none"
          @change="onTemplateFileSelected" />
      </v-card-text>
      <v-card-actions class="px-4 pb-4">
        <v-btn variant="outlined" prepend-icon="mdi-book-open-variant" color="indigo" @click="downloadMarkupGuide">
          Руководство по переменным
        </v-btn>
        <v-spacer />
        <v-btn variant="outlined" color="indigo" prepend-icon="mdi-content-copy"
               @click="openCopyTemplatesDialog">
          Скопировать из другой субсидии
        </v-btn>
        <v-spacer />
        <v-btn variant="text" @click="showTemplateDialog = false">Закрыть</v-btn>
      </v-card-actions>
    </v-card>
  </v-dialog>

  <TemplateBuilderDialog
    v-model="builderOpen"
    :subsidy-id="templateSubsidy?.id ?? null"
    :doc-type="builderDocType"
    @saved="onBuilderSaved"
  />
</template>

<script setup lang="ts">
import { ref } from 'vue'
import { useDisplay } from 'vuetify'
import { useSubsidyTemplates } from '@/composables/subsidies/useSubsidyTemplates'
import TemplateBuilderDialog from './TemplateBuilderDialog.vue'

const { mobile } = useDisplay()

const {
  showTemplateDialog, templateSubsidy, subsidyTemplatesList, templateFileInputRef,
  varsSearch, varsSectionFilter, filteredVars, downloadSubsidyTemplate, triggerTemplateUpload,
  deleteSubsidyTemplate, onTemplateFileSelected, copyVar, downloadMarkupGuide,
  openCopyTemplatesDialog, openTemplateDialog,
} = useSubsidyTemplates()

const builderOpen = ref(false)
const builderDocType = ref<string | null>(null)

function openBuilder(docType: string) {
  builderDocType.value = docType
  builderOpen.value = true
}

function onBuilderSaved() {
  if (templateSubsidy.value) {
    void openTemplateDialog(templateSubsidy.value)
  }
}
// templateFileInputRef используется только через шаблонный ref="templateFileInputRef"
// ниже (composable дёргает .click() из triggerTemplateUpload) — noUnusedLocals не видит
// такое использование в статическом ref-атрибуте, поэтому оставляем явную отметку.
void templateFileInputRef
</script>

<style scoped>
/* .dialog-card/.dialog-title — было в <style scoped> SubsidiesView.vue, пока
   диалог был её частью; вынесено вместе с диалогом (волна 5c) — иначе scoped CSS
   другого файла эти классы не достаёт (проверено на ContractorEditDialog.vue —
   тот же паттерн: каждый диалог держит эти два правила у себя). */
.dialog-card {}
.dialog-title {
  display: flex; align-items: center;
  font-size: 16px !important; font-weight: 600 !important;
  padding: 16px 20px !important;
}
</style>
