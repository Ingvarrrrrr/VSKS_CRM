<template>
  <!-- Phase 23.2: диалог ошибки генерации документа.
       Владелец (28.10.2026, карточка закупки): TZ_DUPLICATES_UNRESOLVED (и
       прочие коды из ACTION_REQUIRED_DOC_CODES — «нужно решить», не баг)
       рисовались как красная «Ошибка генерации документа» со «Скопировать
       ошибку» — хотя это обычное сообщение, которое ждёт решения человека.
       Для этого класса кодов — та же оболочка диалога, но нейтральный
       (не error) заголовок/иконка и без кнопки «Скопировать ошибку» (ей
       нечего копировать — это не баг, трассировки/correlation_id нет смысла
       показывать). ПРАВИЛО №6: список кодов — один, в
       utils/actionRequiredDocCodes.ts, переиспользуется отсюда. -->
  <v-dialog v-model="open" max-width="640">
    <v-card>
      <v-card-title class="d-flex align-center pa-4" :class="isActionRequired ? 'bg-amber-lighten-5' : 'bg-error-lighten-5'">
        <v-icon :icon="isActionRequired ? 'mdi-clipboard-text-clock-outline' : 'mdi-alert-circle'"
          :color="isActionRequired ? 'warning' : 'error'" class="mr-2" />
        <span :class="isActionRequired ? 'text-warning-darken-2' : 'text-error'">
          {{ isActionRequired ? 'Нужно решить перед формированием документа' : 'Ошибка генерации документа' }}
        </span>
        <v-spacer />
        <v-btn icon="mdi-close" variant="text" size="small" @click="open = false" />
      </v-card-title>
      <v-card-text class="pt-4" v-if="info">
        <div class="text-body-1 font-weight-medium mb-2">{{ info.message }}</div>
        <div v-if="info.template" class="text-caption text-medium-emphasis mb-3">
          <v-icon size="14" class="mr-1">mdi-file-document-outline</v-icon>
          {{ info.template_source }}: <code>{{ info.template }}</code>
        </div>
        <!-- Код/correlation_id — техническая деталь для баг-репорта, у
             «решите сами» сообщений нет смысла её показывать (см. комментарий
             выше). -->
        <div v-if="!isActionRequired" class="text-caption text-medium-emphasis mb-3">
          <span v-if="info.code">Код: <code>{{ info.code }}</code></span>
          <span v-if="info.code && info.correlation_id"> · </span>
          <span v-if="info.correlation_id">ID: <code>{{ info.correlation_id }}</code></span>
        </div>
        <v-alert v-if="info.hint" type="info" variant="tonal" density="compact" class="mb-3">
          <div class="text-body-2" style="white-space: pre-line">{{ info.hint }}</div>
        </v-alert>
        <!-- Владелец (28.10.2026): «от сообщения о дублях не идёт стрелочка
             туда, где это надо разместить» — info.duplicate_groups (см.
             backend/app/services/documents/contexts.py::
             _require_tz_duplicates_resolved_for_doc) приходит при
             TZ_DUPLICATES_UNRESOLVED; одна общая кнопка «Показать», а не по
             кнопке на группу — решение принимается ОДНИМ диалогом
             (DuplicateMergeDialog через TzRowsSection.vue), а не по месту
             каждой строки. target 'tz-duplicates' — тот же guideArrowTo,
             что и у других целей (pub-target-tz-duplicates в
             TzRowsSection.vue), второй механизм стрелки не заводим. -->
        <v-list v-if="info.duplicate_groups?.length" density="compact" class="mb-3 bg-transparent">
          <v-list-item v-for="g in info.duplicate_groups" :key="g.key"
            class="px-2" style="border:1px solid rgba(0,0,0,0.08);border-radius:6px" :class="{ 'mb-1': true }">
            <v-list-item-title class="text-body-2">«{{ g.name }}»</v-list-item-title>
            <template #append>
              <v-btn size="small" variant="tonal" color="warning" prepend-icon="mdi-arrow-down-bold"
                @click="open = false; $emit('reveal-field', 'tz-duplicates')">
                Показать
              </v-btn>
            </template>
          </v-list-item>
        </v-list>
        <!-- Владелец (30.09, ФАДМ_2026): «ставки указаны с чеков, что меня
             просят заполнить? нет стрелочки» — общая кнопка «Показать блок
             НДС» уводила к шапке, а не к конкретной строке. Когда бэкенд
             прислал info.missing_items (см. templates.py::
             _require_per_item_vat_rate_for_doc) — список конкретных позиций,
             каждая со своей стрелкой прямо к её строке (guideArrowTo умеет
             target вида 'item:<uid>' — переиспользуем существующий механизм,
             не заводим второй). -->
        <v-list v-if="info.missing_items?.length" density="compact" class="mb-3 bg-transparent">
          <v-list-item v-for="mi in info.missing_items" :key="mi.id"
            class="px-2" style="border:1px solid rgba(0,0,0,0.08);border-radius:6px" :class="{ 'mb-1': true }">
            <v-list-item-title class="text-body-2">
              №{{ mi.num }} {{ mi.name }} <span v-if="mi.stage" class="text-medium-emphasis">— стадия {{ mi.stage }}</span>
            </v-list-item-title>
            <template #append>
              <v-btn size="small" variant="tonal" color="primary" prepend-icon="mdi-arrow-down-bold"
                @click="open = false; $emit('reveal-field', `item:${mi.id}`)">
                Показать
              </v-btn>
            </template>
          </v-list-item>
        </v-list>
        <v-list v-if="info.missing_targets?.length" density="compact" class="mb-3 bg-transparent">
          <v-list-item v-for="(mt, idx) in info.missing_targets" :key="`${mt.target}-${idx}`"
            class="px-2" style="border:1px solid rgba(0,0,0,0.08);border-radius:6px" :class="{ 'mb-1': true }">
            <v-list-item-title class="text-body-2">{{ mt.label }}</v-list-item-title>
            <template #append>
              <v-btn size="small" variant="tonal" color="primary" prepend-icon="mdi-arrow-down-bold"
                @click="open = false; $emit('reveal-field', mt.target)">
                Показать
              </v-btn>
            </template>
          </v-list-item>
        </v-list>
        <v-expansion-panels v-if="!isActionRequired && (info.error_raw || info.error_class)" variant="accordion" :model-value="[]" class="mt-2">
          <v-expansion-panel>
            <v-expansion-panel-title class="text-caption">
              Технические детали ({{ info.error_class }})
            </v-expansion-panel-title>
            <v-expansion-panel-text>
              <pre class="text-caption" style="white-space: pre-wrap; max-height: 200px; overflow: auto">{{ info.error_raw }}</pre>
            </v-expansion-panel-text>
          </v-expansion-panel>
        </v-expansion-panels>
      </v-card-text>
      <v-card-actions class="pa-4 flex-wrap">
        <!-- «Скопировать ошибку» — нечего копировать для «решите сами»:
             это не баг, трассировки нет, а скопированный текст сбивал бы с
             толку (владелец, 28.10.2026). -->
        <v-btn v-if="!isActionRequired" variant="tonal" color="primary" prepend-icon="mdi-content-copy"
          @click="copyDocError">
          Скопировать ошибку
        </v-btn>
        <v-btn variant="text" prepend-icon="mdi-file-document-edit-outline"
          :href="subsidyId ? `/subsidies?openTemplates=${subsidyId}` : '/subsidies'"
          target="_self" @click="open = false"
          v-if="info?.template_source?.includes('субсидии') || info?.code === 'TEMPLATE_RENDER_ERROR'">
          Редактор шаблонов субсидии
        </v-btn>
        <v-btn variant="tonal" color="primary" prepend-icon="mdi-format-list-bulleted"
          @click="open = false; $emit('reveal-field', 'items')"
          v-if="info?.code === 'CONTRACT_ITEMS_REQUIRED'">
          Показать позиции
        </v-btn>
        <!-- Владелец (закупка РЕЕ-2026-00918, 2026-09-16): стрелка после ошибки НДС
             раньше никуда не вела (или уводила к общему заголовку «Позиции закупки») —
             теперь ведёт прямо к единому блоку НДС (id="pub-target-vat" внутри
             панели позиций, см. PurchaseVatBlock.vue). VAT_RATE_REQUIRED покрывает и
             шапочный, и построчный (missing_fields=['items.vat_rate']) варианты. -->
        <!-- Владелец (30.09): построчная ошибка (missing_items заполнен) уже
             показывает СВОИ стрелки на конкретные строки выше — общая кнопка
             «Показать блок НДС» тут лишняя и уводит не туда (к шапке, у
             которой в режиме «НДС для каждой позиции» вообще нет поля
             ставки). Оставляем кнопку только для шапочных вариантов ошибки. -->
        <v-btn variant="tonal" color="primary" prepend-icon="mdi-percent-outline"
          @click="open = false; $emit('reveal-field', 'vat')"
          v-if="(info?.code === 'VAT_RATE_REQUIRED' || info?.code === 'VAT_EXEMPTION_ARTICLE_REQUIRED') && !info?.missing_items?.length">
          Показать блок НДС
        </v-btn>
        <v-spacer />
        <v-btn @click="open = false">Закрыть</v-btn>
      </v-card-actions>
    </v-card>
  </v-dialog>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { useToast, type ToastType } from '@/composables/useToast'
import { isActionRequiredDocCode } from '@/utils/actionRequiredDocCodes'

const open = defineModel<boolean>({ default: false })

const props = defineProps<{
  info: any
  purchaseId: number | null
  subsidyId: number | null
}>()

defineEmits<{ (e: 'reveal-field', target: string): void }>()

// Владелец (28.10.2026): «это не ошибка, а просто сообщение» — коды из
// ACTION_REQUIRED_DOC_CODES (ПРАВИЛО №6, единый список) рисуются
// нейтральным/жёлтым заголовком без «Скопировать ошибку», см. шаблон выше.
const isActionRequired = computed(() => isActionRequiredDocCode(props.info?.code))

const toast = useToast()
function showSnack(text: string, color: ToastType = 'success', opts?: { duration?: number }) {
  toast.addToast(text, color, opts)
}

const copyDocError = async () => {
  if (!props.info) return
  const i = props.info as any
  const lines = [
    'Ошибка генерации документа',
    `Покупка: #${props.purchaseId} (субсидия id=${props.subsidyId ?? '—'})`,
    `Шаблон: ${i.template ?? ''} (${i.template_source ?? ''})`,
    `Код: ${i.code ?? ''}${i.correlation_id ? ` · correlation_id=${i.correlation_id}` : ''}`,
    `Класс: ${i.error_class ?? ''}`,
    '',
    'Сообщение:',
    i.message ?? '',
    '',
    'Сырой текст:',
    i.error_raw ?? '',
  ]
  if (i.hint) {
    lines.push('', 'Подсказка:', i.hint)
  }
  if (i.traceback) {
    lines.push('', 'Traceback:', String(i.traceback).slice(0, 4000))
  }
  const txt = lines.join('\n')
  try {
    await navigator.clipboard.writeText(txt)
    showSnack('Текст ошибки скопирован в буфер обмена', 'success', { duration: 2500 })
  } catch {
    // Fallback для http-контекста или ограничений permission
    try {
      const ta = document.createElement('textarea')
      ta.value = txt
      ta.style.position = 'fixed'
      ta.style.opacity = '0'
      document.body.appendChild(ta)
      ta.select()
      document.execCommand('copy')
      document.body.removeChild(ta)
      showSnack('Текст ошибки скопирован', 'success', { duration: 2500 })
    } catch {
      showSnack('Не удалось скопировать. Выделите текст в блоке «Технические детали» и Ctrl+C', 'error')
    }
  }
}
</script>
