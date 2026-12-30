<template>
  <div class="d-flex align-center justify-space-between mb-6">
    <div>
      <h1 class="text-h5 font-weight-bold" v-if="!isEdit || purchaseLoaded">
        {{ pageTitle }}
      </h1>
      <div v-else class="text-h5 font-weight-bold text-medium-emphasis">…</div>
      <div class="d-flex align-center gap-2 mt-1">
        <!-- Владелец (2026-09-02, закупка РЕЕ-2026-00904): статус-меню (в т.ч. откат назад)
             доступно account_owner/superadmin (isSaas) и администраторам (isAdmin). -->
        <v-menu v-if="(isSaas || isAdmin) && isEdit && purchaseId">
          <template #activator="{ props: menuProps }">
            <v-btn
              v-bind="menuProps"
              size="small"
              :color="statusColor[form.status] || 'grey'"
              variant="tonal"
              :loading="forcingOrderStatus"
              :prepend-icon="isSaas ? 'mdi-shield-crown' : undefined"
              append-icon="mdi-chevron-down"
              title="Сменить или откатить статус закупки"
            >
              {{ statusLabel[form.status] || form.status }}
            </v-btn>
          </template>
          <v-list density="compact">
            <v-list-item
              v-for="s in statusOrder"
              :key="s"
              :active="s === form.status"
              :disabled="s === form.status"
              @click="forceOrderStatus(s)"
            >
              <template #prepend><v-icon :color="statusColor[s]" icon="mdi-circle-medium" /></template>
              <v-list-item-title>{{ statusLabel[s] }}</v-list-item-title>
            </v-list-item>
          </v-list>
        </v-menu>
        <v-chip v-else-if="isEdit && form.status" :color="statusColor[form.status]" size="small" variant="tonal">
          {{ statusLabel[form.status] }}
        </v-chip>
        <v-chip v-if="form.substatus" size="x-small" variant="outlined" color="teal">
          {{ substatusOptions.find(o => o.value === form.substatus)?.title || form.substatus }}
        </v-chip>
        <!-- Владелец (30.09): «Без ТЗ» — согласующий заявки разрешил закупке
             уйти без технического задания (то же послабление, что у
             purchase_method='advance', см. Wish.tz_not_required). Плашка
             видна независимо от способа закупки — и на авансовых тоже можно
             увидеть, что решение явное, если оно есть. -->
        <v-tooltip v-if="isEdit && purchaseData?.tz_not_required" location="top"
          :text="purchaseData?.tz_waived_by_name ? `Решение согласующего: ${purchaseData.tz_waived_by_name}` : 'Решение согласующего заявки'">
          <template #activator="{ props: tzProps }">
            <v-chip v-bind="tzProps" size="x-small" variant="tonal" color="deep-purple" prepend-icon="mdi-file-document-remove-outline">
              Без ТЗ{{ purchaseData?.tz_waived_by_name ? ` — ${purchaseData.tz_waived_by_name}` : '' }}
            </v-chip>
          </template>
        </v-tooltip>
        <!-- Владелец, 2026-09-15: «поставить кнопку Остановить закупку», в т.ч. на
             карточке — обратная операция (возобновить) для уже остановленной. -->
        <v-btn v-if="isEdit && purchaseData?.stopped_at" size="x-small" variant="tonal" color="success"
          prepend-icon="mdi-play-circle-outline" @click="onResumePurchase">
          Возобновить
        </v-btn>
        <v-tooltip v-else-if="isEdit && purchaseId" location="top" :text="stopButtonTooltip">
          <template #activator="{ props: stopProps }">
            <span v-bind="stopProps">
              <v-btn size="x-small" variant="tonal" color="error" :prepend-icon="stopButtonIcon"
                :disabled="stopButtonDisabled" @click="onStopPurchase">
                {{ stopButtonLabel }}
              </v-btn>
            </span>
          </template>
        </v-tooltip>
        <!-- Владелец, сессия 16.10.2026: «копировать закупку в другую субсидию» —
             та же кнопочная группа, что «Остановить»/«Возобновить» выше. Видна
             только с правом purchase.copy_to_subsidy (см. PurchaseCopyToSubsidyDialog.vue,
             composables/purchaseTransfer/usePurchaseTransfer.ts). -->
        <v-btn v-if="isEdit && purchaseId && canCopyToSubsidy" size="x-small" variant="tonal" color="indigo"
          prepend-icon="mdi-swap-horizontal-bold" @click="onCopyToSubsidy">
          Скопировать в субсидию…
        </v-btn>
        <!-- Актуализировать по плану ФЭО (если в плане изменилось количество: 10 БОП → 0 или 10 → 4) -->
        <v-btn
          v-if="isEdit && purchaseId && ['wishes', 'plan_schedule', 'work_in_progress'].includes(form?.status || purchaseData?.status)"
          size="x-small"
          variant="tonal"
          color="deep-purple"
          prepend-icon="mdi-sync"
          :loading="syncingPlan"
          title="Сверить и обновить позиции закупки по актуальному плану ФЭО"
          @click="onSyncFromPlan"
        >
          Актуализировать по плану
        </v-btn>
        <v-btn
          v-if="isEdit && purchaseId && canCorrect && (form?.status || purchaseData?.status) !== 'cancelled'"
          size="x-small"
          variant="tonal"
          color="amber-darken-2"
          prepend-icon="mdi-file-edit-outline"
          title="Скорректировать категорию ФЭО, плановые позиции или мероприятие без сброса закупки"
          @click="onCorrectPurchase?.()"
        >
          Корректировка
        </v-btn>
        <v-chip
          v-if="isEdit && corrections?.category_corrected"
          size="x-small"
          color="warning"
          variant="tonal"
          prepend-icon="mdi-history"
          class="cursor-pointer"
          title="Посмотреть историю корректировок категории ФЭО"
          @click="onOpenCorrectionHistory?.()"
        >
          Категория корректировалась
        </v-chip>
        <v-chip
          v-if="isEdit && corrections?.event_corrected"
          size="x-small"
          color="info"
          variant="tonal"
          prepend-icon="mdi-history"
          class="cursor-pointer"
          title="Посмотреть историю корректировок мероприятия"
          @click="onOpenCorrectionHistory?.()"
        >
          Мероприятие корректировалось
        </v-chip>
        <v-icon v-if="form.is_monthly_payment" size="small" color="blue" title="Ежемесячный платёж">mdi-calendar-sync</v-icon>
        <span v-if="isEdit && form.registry_number" class="text-caption text-medium-emphasis">
          Реестр: {{ form.registry_number }}
        </span>
        <v-fade-transition>
          <span v-if="draftSaved" class="text-caption text-success">
            <v-icon size="12" icon="mdi-cloud-check" /> Черновик сохранён
          </span>
        </v-fade-transition>
        <v-btn v-if="!isEdit && hasDraft" size="x-small" variant="outlined" color="warning"
          prepend-icon="mdi-delete-sweep" @click="clearDraft(); showSnack('Черновик удалён')">
          Очистить черновик
        </v-btn>
      </div>
    </div>
    <div class="d-flex align-center ga-2">
      <v-btn
        v-if="canDelete"
        color="error"
        variant="tonal"
        prepend-icon="mdi-delete"
        :loading="deleting"
        @click="onDeletePurchase?.()"
      >
        Удалить
      </v-btn>
      <v-btn variant="outlined" prepend-icon="mdi-arrow-left" :to="backRoute">К списку</v-btn>
    </div>
  </div>

  <!-- Задача владельца (сессия 2026-08-21): плашка превышения ФЭО + строка «Создана
       из заявки №N». См. computed-и purchaseExcess*/purchaseData выше — оба блока
       тихо не рендерятся, пока backend-агент не досчитал соответствующие поля в
       GET /api/purchases/{id} (v-if по наличию полей, не заглушки). -->
  <!-- Владелец, 2026-09-15: тот же баннер, что и в списке «Закупки»
       (OrdersTable.vue/OrdersCards.vue), теперь единый компонент (ПРАВИЛО №6). -->
  <PurchaseStoppedBanner v-if="isEdit && purchaseData?.stopped_at" class="mb-3"
    :stopped-by-name="purchaseData.stopped_by_name" :stopped-at="purchaseData.stopped_at" :stopped-reason="purchaseData.stopped_reason" />

  <div v-if="isEdit && purchaseData?.feo_excess" class="feo-excess-culprit mb-3">
    <v-icon size="16" icon="mdi-alert-decagram" class="mr-1" />
    <span>{{ purchaseExcessText }}</span>
    <v-chip size="x-small" :color="purchaseExcessStateColor" variant="flat" class="ml-1">
      {{ purchaseExcessStateText }}
    </v-chip>
  </div>

  <!-- Владелец (2026-09-02): «уведомление глобально, если позиция категории
       ФЭО вверху и в каждом товаре не соответствует друг другу — об этом
       должен быть алярм прям стоять». По образцу .purchase-stopped-banner
       (OrdersView.vue) — крупная рамка на всю ширину, держится, пока
       расхождение есть (не таймаут-снэкбар). Красный занят остановкой
       закупки — здесь предупреждающий (амбер) цвет. См. GET /api/purchases/{id}
       → feo_mismatch/feo_mismatch_items (app.routers.purchases._compute_purchase_feo_mismatch). -->
  <div v-if="isEdit && purchaseData?.feo_mismatch" class="feo-mismatch-banner mb-3">
    <div class="feo-mismatch-banner__head">
      <v-icon icon="mdi-alert" size="18" class="mr-1" />
      <span class="feo-mismatch-banner__title">РАСХОЖДЕНИЕ КАТЕГОРИИ ФЭО</span>
    </div>
    <div class="feo-mismatch-banner__hint">
      Категория ФЭО у закупки и у товаров не совпадает. Выберите плановую позицию
      из нужной категории либо исправьте категорию — иначе лист согласования и
      план ФЭО разъедутся.
    </div>
    <ul class="feo-mismatch-banner__list">
      <li v-for="mi in (purchaseData?.feo_mismatch_items || [])" :key="mi.item_id">
        {{ mi.message }}
      </li>
    </ul>
    <!-- Владелец (2026-09-02): чинит ровно то, что описывает reason='header'/'both' —
         видна только пока «разные категории для каждого товара» выключены и есть
         хоть одна позиция со своей (протухшей) категорией. См. fixFeoMismatchOwnCategories. -->
    <v-btn v-if="feoMismatchFixableItems.length" size="small" variant="tonal" color="warning"
      prepend-icon="mdi-broom" :loading="fixingFeoMismatch" class="mt-2"
      @click="fixFeoMismatchOwnCategories">
      Убрать свои категории у позиций ({{ feoMismatchFixableItems.length }})
    </v-btn>
  </div>
  <!-- Владелец (19.10.2026, решение по жёсткому потолку субсидии, п.2):
       «Стоит: план субсидии выше ФЭО на X» — НЕПРОХОДИМЫЙ гейт (в отличие от
       feo-excess-culprit выше, который только предупреждение), см.
       app.services.purchase_ceiling_block / subsidy_ceiling.py. -->
  <v-alert v-if="isEdit && purchaseData?.ceiling_blocked" type="error" variant="tonal" density="comfortable" class="mb-3" icon="mdi-alert-octagon">
    <div class="font-weight-bold mb-1">
      Стоит: план субсидии выше ФЭО на {{ formatMoney(purchaseData.ceiling_over_amount) }}
    </div>
    <div class="text-body-2 mb-2">
      Закупка не продвинется дальше «Плана закупок» (в работу/договор), пока план не уменьшат
      или не найдут деньги.
    </div>
    <v-btn size="small" variant="flat" color="error" prepend-icon="mdi-cash-sync" @click="openCeilingFunding">
      Где взять деньги
    </v-btn>
  </v-alert>
  <!-- Несоответствие статьи расходов: план ФЭО vs выписка Scroller -->
  <v-alert
    v-if="isEdit && purchaseData?.statement_article_mismatch"
    type="error"
    variant="tonal"
    density="compact"
    class="mb-3"
    icon="mdi-alert-decagram"
  >
    <div class="font-weight-bold mb-1">
      Несоответствие статьи расходов ({{ purchaseData.statement_article_mismatch.status === 'kind_mismatch' ? '200 ↔ 300' : 'код статьи' }})
      <template v-if="(purchaseData.statement_article_mismatch.mismatch_count ?? 0) > 1">
        · {{ purchaseData.statement_article_mismatch.mismatch_count }} п/п
      </template>
    </div>
    <div class="text-body-2">{{ purchaseData.statement_article_mismatch.message }}</div>
    <div class="text-caption mt-1">
      <b>План ФЭО:</b>
      {{ purchaseData.statement_article_mismatch.plan_code || 'не указан' }}
      <template v-if="purchaseData.statement_article_mismatch.plan_feo_name">
        — {{ purchaseData.statement_article_mismatch.plan_feo_name }}
      </template>
      ·
      <b>Выписка Scroller:</b>
      {{ purchaseData.statement_article_mismatch.statement_code_short || purchaseData.statement_article_mismatch.statement_code || '—' }}
      <template v-if="purchaseData.statement_article_mismatch.statement_expense_name">
        — {{ purchaseData.statement_article_mismatch.statement_expense_name }}
      </template>
      <template v-if="purchaseData.statement_article_mismatch.payment_number">
        · П/п №{{ purchaseData.statement_article_mismatch.payment_number }}
        <template v-if="purchaseData.statement_article_mismatch.payment_date">
          от {{ fmtControlDate(purchaseData.statement_article_mismatch.payment_date) }}
        </template>
      </template>
    </div>
  </v-alert>
  <div v-if="isEdit && purchaseData?.wish_id" class="text-caption text-medium-emphasis mb-3 d-flex align-center ga-1 flex-wrap">
    <v-icon size="14" icon="mdi-file-document-outline" />
    <span>Создана из заявки №{{ purchaseData.wish_id }}{{ purchaseData.wish_title ? ` «${purchaseData.wish_title}»` : '' }}</span>
    <v-btn size="x-small" variant="text" color="primary"
      @click="goToWish(purchaseData.wish_id)">
      Открыть заявку
    </v-btn>
  </div>
  <!-- Владелец (2026-08-21, дефект «отцеплённая закупка»): status='wishes' —
       закупка скрыта из реестра (см. backend list_purchases). Чип «Желания
       сотрудников» сам по себе ничего не объясняет — прямо говорим, что
       происходит: ждёт одобрения заявки (ещё не в плане) или отцеплена
       обратно в черновик (force_wish_status/принудительный откат). -->
  <v-alert v-if="isEdit && purchaseData?.status === 'wishes' && purchaseData?.wish_id"
    type="warning" variant="tonal" density="compact" class="mb-3">
    {{ wishWithdrawnBannerText }}
  </v-alert>
</template>

<script setup lang="ts">
// Шапка формы закупки (заголовок/статус-чип/SaaS force-status/индикатор
// черновика) + баннеры превышения ФЭО и «создано из заявки». Вынесено из
// CreateOrderView.vue (рефакторинг без изменения поведения, часть 3) —
// form/purchaseData остаются в родителе, сюда приходят пропом; действия,
// требующие вызова родительских функций (forceOrderStatus/clearDraft/
// showSnack/fixFeoMismatchOwnCategories/переход к заявке) — тоже пропами-колбэками.
import { computed } from 'vue'
import PurchaseStoppedBanner from '@/components/orders/PurchaseStoppedBanner.vue'
import {
  canStopPurchase,
  isAdvancePaymentRefusal as isAdvancePaymentRefusalFor,
  stopButtonLabelFor, stopButtonIconFor, stopButtonTooltipFor,
} from '@/composables/orders/ordersLabels'
import { formatMoney } from '@/utils/formatMoney'
import { fmtControlDate } from '@/utils/paymentNumberSort'
import { useFundingSources } from '@/composables/subsidies/useFundingSources'

interface Props {
  form: any
  isEdit: boolean
  purchaseLoaded: boolean
  pageTitle: string
  isSaas: boolean
  isAdmin?: boolean
  canDelete?: boolean
  deleting?: boolean
  onDeletePurchase?: () => void
  purchaseId: number | null
  statusOrder: string[]
  statusLabel: Record<string, string>
  statusColor: Record<string, string>
  forcingOrderStatus: boolean
  substatusOptions: Array<{ value: string; title: string }>
  hasDraft: boolean
  draftSaved: boolean
  backRoute: string
  purchaseData: any
  purchaseExcessText: string
  purchaseExcessStateColor: string
  purchaseExcessStateText: string
  feoMismatchFixableItems: any[]
  fixingFeoMismatch: boolean
  wishWithdrawnBannerText: string
  forceOrderStatus: (s: string) => void
  clearDraft: () => void
  showSnack: (msg: string, type?: any, opts?: any) => void
  fixFeoMismatchOwnCategories: () => void
  goToWish: (wishId: number) => void
  // Владелец, 2026-09-15: кнопка «Остановить/Возобновить закупку» — открытие
  // общего диалога (usePurchaseStop.ts) живёт в родителе (CreateOrderView.vue),
  // здесь только вызов колбэка (тот же приём, что forceOrderStatus/clearDraft выше).
  onStopPurchase: () => void
  onResumePurchase: () => void
  // Владелец, сессия 16.10.2026: кнопка «Скопировать в субсидию…» — открытие
  // PurchaseCopyToSubsidyDialog.vue живёт в родителе (CreateOrderView.vue), как
  // и onStopPurchase/onResumePurchase выше; видимость — по праву
  // purchase.copy_to_subsidy (authStore.hasAction, считается в родителе).
  onCopyToSubsidy: () => void
  canCopyToSubsidy: boolean
  syncingPlan?: boolean
  onSyncFromPlan?: () => void
  canCorrect?: boolean
  onCorrectPurchase?: () => void
  corrections?: { category_corrected?: boolean; event_corrected?: boolean; planned_corrected?: boolean } | null
  onOpenCorrectionHistory?: () => void
  // Квик-план 2026-10-02 (деньги субсидии, шаг 6, авансовый вариант Б): на
  // стадии 'delivered' у авансового кнопка «Остановить» ниже физически и есть
  // «Отказать в оплате» директора (can_stop_purchase расширил порог до 'paid'
  // именно для purchase_method='advance', см. app/services/purchase_stop.py) —
  // переиспользуем ТУ ЖЕ кнопку/диалог (ПРАВИЛО №6, второй механизм не заводим),
  // только перелейблиаем и гейтим тем же правом 'advance_payment_decision', что
  // и «Оплачено» (CreateOrderView.vue::canDecideAdvancePayment). Опционален —
  // по умолчанию true, чтобы не ломать остальные вызовы этого компонента.
  canDecideAdvancePayment?: boolean
}
const props = withDefaults(defineProps<Props>(), { canDecideAdvancePayment: true })

// Владелец (19.10.2026, решение по жёсткому потолку субсидии, п.2): «Где
// взять деньги» для значка ceiling_blocked — ТОТ ЖЕ диалог/композабл, что у
// плитки «Запланировано» и у значков в OrdersTable.vue/OrdersCards.vue
// (ПРАВИЛО №6, второй диалог не заводим).
const funding = useFundingSources()
function openCeilingFunding() {
  const subsidyId = props.purchaseData?.subsidy_id
  if (!subsidyId) return
  funding.openFundingSources({ subsidyId, amount: props.purchaseData?.ceiling_over_amount ?? null })
}

// Та же граница «можно ли остановить», что и в списке «Закупки»
// (composables/orders/ordersLabels.ts::canStopPurchase, ПРАВИЛО №6).
const stopCheck = computed(() => props.purchaseData ? canStopPurchase(props.purchaseData) : { allowed: false, reason: null })

// Квик-план 2026-10-02 (шаг 6/7): стадия delivered у авансового — это решение
// директора «Оплачено»/«Отказать в оплате», не ранняя произвольная остановка.
// Подпись/иконка/подсказка — единственный источник ordersLabels.ts (тот же,
// что теперь читают OrdersTable.vue/OrdersCards.vue, Правило №6, не дублируем
// текст кнопки в третьем месте). form.status — ЖИВОЙ статус формы (может
// отличаться от purchaseData.status до сохранения), поэтому собираем
// «эффективный» объект для этих трёх хелперов; stopCheck (можно ли вообще
// остановить) остаётся на purchaseData как раньше.
const effectiveStopItem = computed(() => ({
  ...(props.purchaseData || {}),
  status: props.form?.status ?? props.purchaseData?.status,
}))
const isAdvancePaymentRefusal = computed(() => isAdvancePaymentRefusalFor(effectiveStopItem.value))
const stopButtonLabel = computed(() => stopButtonLabelFor(effectiveStopItem.value))
const stopButtonIcon = computed(() => stopButtonIconFor(effectiveStopItem.value))
const stopButtonTooltip = computed(() => stopButtonTooltipFor(effectiveStopItem.value, props.canDecideAdvancePayment))
const stopButtonDisabled = computed(() =>
  !stopCheck.value.allowed || (isAdvancePaymentRefusal.value && !props.canDecideAdvancePayment),
)
</script>

<style scoped>
/* «Заметный сигнал превышения» — по образцу .feo-excess-culprit в SubsidiesView.vue
   (сознательно крупнее и контрастнее .feo-plan-note — задача владельца, сессия
   2026-08-21: «в карточке закупки видно превышение»). Scoped-стиль, дублируется
   как и остальные per-view карточки в этом проекте (не вынесен в общий CSS, т.к.
   применяется только к заголовку карточки закупки). */
.feo-excess-culprit {
  display: flex; align-items: center; flex-wrap: wrap; gap: 4px;
  font-size: 13px; font-weight: 700; line-height: 1.4; white-space: normal;
  color: #7f1d1d; background: rgba(239, 68, 68, 0.12); border: 1px solid rgba(239, 68, 68, 0.45);
  border-radius: 6px; padding: 6px 10px; max-width: 100%;
}

/* Владелец (2026-09-02): «алярм» расхождения категории ФЭО шапка/товар/план —
   по образцу .purchase-stopped-banner (OrdersView.vue), но предупреждающий
   (амбер), т.к. красный там занят остановкой закупки. Держится, пока
   purchaseData.feo_mismatch=true — не самозакрывающийся снэкбар. */
.feo-mismatch-banner {
  width: 100%;
  border: 2px solid #b45309;
  background: #fffbeb;
  color: #7c2d12;
  border-radius: 6px;
  padding: 10px 14px;
}
.feo-mismatch-banner__head {
  display: flex;
  align-items: center;
}
.feo-mismatch-banner__title {
  font-weight: 800;
  font-size: 0.92rem;
  letter-spacing: 0.02em;
}
.feo-mismatch-banner__hint {
  font-size: 0.8rem;
  font-weight: 500;
  margin-top: 2px;
  opacity: 0.92;
}
.feo-mismatch-banner__list {
  margin: 6px 0 0;
  padding-left: 20px;
  font-size: 0.8rem;
  font-weight: 600;
}
.feo-mismatch-banner__list li {
  margin-bottom: 2px;
}
</style>
