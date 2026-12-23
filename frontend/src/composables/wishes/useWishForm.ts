// useWishForm.ts — состояние и сохранение карточки заявки (create/edit), вынесено
// из WishesView.vue при разбиении на WishFormDialog.vue. Дословный перенос логики:
// wishForm, FEO-каскад заголовка, гейты редактируемости, buildWishPayload/saveWish,
// открытие create/edit диалога, T3-подсказки недостающих дат/категории, undo/redo.
//
// Часть кросс-композабловых вызовов (loadWishMembers/loadWishApprovers/ensureApprovers
// из useWishApprovers.ts, snapshotWishItemsFeo из useWishItemsFeoAutosave.ts) передаётся
// сюда через параметр hooks у openEditDialog/saveWish — это сохраняет ТОЧНО ту же
// последовательность вызовов внутри одного try/finally, что была в исходном файле
// (см. комментарии внутри), вместо циклической зависимости композаблов друг на друга.
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useUndoRedo } from '@/composables/useUndoRedo'
import { useFeoLeaves } from '@/composables/useFeoLeaves'
import { useFeoTreeNodes } from '@/composables/useFeoTreeNodes'
import { useFeoNodeAmounts } from '@/composables/useFeoNodeAmounts'
import { ACTIONS } from '@/constants/permissionActions'
import { useFeoPlannedResiduals } from '@/composables/useFeoPlannedResiduals'
import { numOrNull } from '@/utils/numberFormat'
import { productPhotoSrc } from '@/utils/productPhoto'
import { isWishItemCategoryLockedByPlan, shouldKeepPlannedItemOnCategoryChange } from '@/utils/feoItemLock'
import { resolveWishFeoMissingTarget } from './wishFeoMissingTarget'
import { normalizeOkeiUnit } from '@/composables/useOkeiUnits'
import type { WishesContext } from './useWishesContext'
import type { Wish } from './wishTypes'
import type { EnsureApproversOutcome } from './useWishApprovers'

export interface OpenEditHooks {
  // Вызывается ПОСЛЕ заполнения формы/позиций, но ДО завершения try/finally
  // (wishDialogLoading всё ещё true) — ровно там же, где исходный openEditDialog
  // звал loadWishMembers/loadWishApprovers/снимки ФЭО.
  afterItemsFilled?: () => Promise<void> | void
}

export function useWishForm(deps: {
  ctx: WishesContext
  apiFetch: typeof import('@/api').apiFetch
  reloadActiveTab: () => Promise<void>
  ensureApprovers: (wishId: number) => Promise<EnsureApproversOutcome>
  // Участники, добавленные ДО первого сохранения новой заявки («совместное
  // создание») — живут в useWishApprovers.ts (wishMembers), но должны быть
  // прикреплены к заявке сразу после её создания здесь же, в saveWish (см.
  // оригинальный WishesView.vue::saveWish). getStagedMemberUserIds читает их
  // текущий список, reloadStagedMembers перезагружает его с сервера после
  // прикрепления (тот же loadWishMembers из useWishApprovers.ts).
  getStagedMemberUserIds: () => number[]
  reloadStagedMembers: () => Promise<void>
  // QA-фикс: оригинал (WishesView.vue::saveWish, ветка «черновик создан, но
  // ensureApprovers не нашёл согласующего») звал loadWishMembers()/loadWishApprovers()
  // ПЕРЕД reloadActiveTab() — обе живут в useWishApprovers.ts.
  reloadApprovers: () => Promise<void>
}) {
  const { ctx, apiFetch, reloadActiveTab, ensureApprovers, getStagedMemberUserIds, reloadStagedMembers, reloadApprovers } = deps
  const { showSnack, currentUserId, isAdmin, can } = ctx

  // Create/edit dialog
  const wishDialog = ref(false)
  const wishDialogLoading = ref(false)
  const editingWishId = ref<number | null>(null)
  const editingWish = ref<Wish | null>(null)
  const wishDateMode = ref<'common' | 'per_item'>('common')

  // T3: error state for «missing needed dates» when converting/approving
  const wishConvertError = ref<{ message: string; missingItemIds: number[]; missingItemNames: string[] } | null>(null)

  // Гейт правки состава согласованной заявки (владелец, лист 2 №4, 2026-09-20):
  // PUT /wishes/{id} на approved/converted, у которой изменился состав, вернул
  // 409 (backend/app/services/wish_distribution.py::_withdraw_wish_from_plan —
  // связанная закупка уже ушла дальше «Плана закупок», откат запрещён). Вместо
  // голого текста в snackbar — понятный диалог (WishConvertedEditGate.vue,
  // рендерится в WishFormDialog.vue), reason = сырое сообщение сервера (какая
  // именно закупка блокирует).
  const convertedEditGateDialog = ref(false)
  const convertedEditGateReason = ref<string | null>(null)

  watch(wishDialog, (v) => { if (!v) { dismissValidationArrows(); wishConvertError.value = null; convertedEditGateDialog.value = false; convertedEditGateReason.value = null } })

  watch(wishDateMode, (mode, prev) => {
    if (mode === 'per_item' && prev === 'common') {
      const d = wishForm.value.desired_date
      if (!d) return
      for (const it of wishForm.value.items as any[]) {
        if (!it.needed_date) it.needed_date = d
      }
    }
  })

  // Владелец (сессия 2026-08-19): «Должна быть возможность задать дату поставки всем
  // позициям заявки одновременно».
  function applyCommonDateToAllItems() {
    const d = wishForm.value.desired_date
    if (!d) return
    const items = (wishForm.value.items as any[]).filter(
      (it) => (it.item_name || '').toString().trim() || Number(it.total_price) || Number(it.quantity)
    )
    if (!items.length) return
    const hasDifferent = items.some((it) => it.needed_date && it.needed_date !== d)
    if (hasDifferent) {
      if (!confirm('У части позиций уже указана другая дата поставки. Заменить её выбранной датой у ВСЕХ позиций?')) return
    }
    for (const it of items) it.needed_date = d
    showSnack('Дата поставки проставлена всем позициям')
  }

  const wishFormRef = ref<any>(null)
  const wishSubmitBtnRef = ref<any>(null)
  const itemsEditorRef = ref<any>(null)

  // Стрелочки к незаполненным полям (паттерн из CreateOrderView)
  const validationArrowsActive = ref(false)
  const validationArrowFrom = ref<HTMLElement | null>(null)
  const validationArrowTargets = ref<HTMLElement[]>([])
  let validationArrowsTimer: number | null = null
  function dismissValidationArrows() {
    validationArrowsActive.value = false
    validationArrowFrom.value = null
    validationArrowTargets.value = []
    if (validationArrowsTimer) { window.clearTimeout(validationArrowsTimer); validationArrowsTimer = null }
  }
  // Общий хелпер: рисует стрелки от кнопки «Отправить/Сохранить» к переданным целям.
  function pointArrowsTo(targets: HTMLElement[]) {
    if (!targets.length) return
    let btn = (wishSubmitBtnRef.value?.$el ?? wishSubmitBtnRef.value) as HTMLElement | null
    if (!btn) {
      btn = document.querySelector(
        '.v-dialog--active [data-action="approve"], .v-overlay--active [data-action="approve"], .v-dialog--active .wish-approve-btn, .v-overlay--active .wish-approve-btn'
      ) as HTMLElement | null
      if (!btn) {
        btn = document.querySelector(
          '.v-dialog--active .v-card-actions .v-btn--variant-elevated, .v-dialog--active .v-card-actions .v-btn'
        ) as HTMLElement | null
      }
    }
    if (!btn) return
    validationArrowFrom.value = btn
    validationArrowTargets.value = targets.slice(0, 8)
    validationArrowsActive.value = true
    if (validationArrowsTimer) window.clearTimeout(validationArrowsTimer)
    validationArrowsTimer = window.setTimeout(dismissValidationArrows, 8000)
  }
  function showValidationArrows() {
    const formEl = wishFormRef.value?.$el as HTMLElement | undefined
    if (!formEl) return
    const allErrors = Array.from(formEl.querySelectorAll('.v-input.v-input--error')) as HTMLElement[]
    if (!allErrors.length) return
    const headerErrors = allErrors.filter(el => el.closest('[data-field]'))
    const restErrors = allErrors.filter(el => !el.closest('[data-field]'))
    const errors = [...headerErrors, ...restErrors].slice(0, 8)
    const btn = (wishSubmitBtnRef.value?.$el ?? wishSubmitBtnRef.value) as HTMLElement | null
    if (!btn) return
    errors[0]?.scrollIntoView({ behavior: 'smooth', block: 'center' })
    validationArrowFrom.value = btn
    validationArrowTargets.value = errors.slice(0, 8)
    validationArrowsActive.value = true
    if (validationArrowsTimer) window.clearTimeout(validationArrowsTimer)
    validationArrowsTimer = window.setTimeout(dismissValidationArrows, 8000)
  }
  const saving = ref(false)
  // Серверные ошибки валидации по полям: {desired_date: 'неверный формат даты'}.
  const serverFieldErrors = ref<Record<string, string>>({})

  const wishForm = ref({
    title: '' as string,
    subsidy_id: null as number | null,
    feo_category_id: null as number | null,
    assigned_to: null as number | null,
    event_id: null as number | null,
    justification: '',
    priority: 'medium' as string,
    desired_date: '',
    items: [] as any[],
    status: 'draft' as string,
    executor_id: null as number | null,
    execution_deadline: '' as string,
    vat_mode: 'uniform' as string,
    // Владелец (2026-09-17): «ещё раз введи возможность поставить «Ещё не
    // знаю»» — null = решение по НДС ещё не принято (контрагент на этапе
    // заявки часто не выбран); по умолчанию для новой заявки, в отличие от
    // закупки (CreateOrderView.vue::form.vat_applicable = true), намеренно.
    vat_applicable: null as boolean | null,
    vat_rate: null as number | null,
    vat_exemption_article: '' as string,
    // 2026-10-02 (.planning/quick/2026-10-02-vat-on-top): цена ТЗ заявки введена
    // без НДС — переносится в закупку при конвертации (plan_to_wish/wish_to_purchase).
    tz_vat_on_top: false as boolean,
    contractor_id: null as number | null,
    contractor_name: '' as string,
    feo_per_item: false as boolean,
    // Форма договора заявки (владелец, 2026-09-15) — mirrors Purchase.contract_form,
    // источник спец-полей позиций («Проживание»/«Перевозки автобусом»/«Питание»)
    // ДО конвертации в закупку. См. composables/items/useItemForm.ts.
    contract_form: null as string | null,
    // Договор заявки — необязательный (владелец, 12.10.2026, план
    // lazy-swimming-hollerith.md, п.2). В списке только РАМОЧНЫЕ договоры (см.
    // FRAMEWORK_CONTRACT_TYPES/loadWishFrameworkContracts ниже). При переводе
    // заявки в закупку переезжает в Purchase.contract_id (wish_convert.py/
    // wish_distribution.py), закупка становится заказом этого договора
    // существующим механизмом framework_seq.
    contract_id: null as number | null,
  })

  // Договор заявки — только рамочные типы, тот же набор, что
  // app/routers/purchase_budget.py::FRAMEWORK_TYPES на бэкенде.
  const FRAMEWORK_CONTRACT_TYPES = ['framework_cumulative', 'framework_with_amount']
  const wishContractOptions = ref<any[]>([])
  const wishContractLoading = ref(false)
  // Предзаполнение автокомплита договора при открытии карточки — тот же
  // приём, что у wishContractorInitial выше: показываем номер/контрагента из
  // уже загруженной карточки заявки (_enrich на бэкенде), не дожидаясь
  // отдельного запроса списка договоров.
  const wishContractInitial = computed(() => {
    const id = wishForm.value.contract_id
    if (!id) return null
    const num = (editingWish.value as any)?.contract_number
    const ctr = (editingWish.value as any)?.contract_contractor_name
    const title = num ? `${num}${ctr ? ' · ' + ctr : ''}` : `Договор #${id}`
    return { id, number: num || title, contractor_name: ctr || '' }
  })
  // Владелец (22.10.2026, заявка №209): список сужен до рамочных договоров
  // организации субсидии ЗАЯВКИ — only_subsidy_org=true убирает группу 3
  // (другая организация) на бэкенде (ПРАВИЛО №6, единственная формула —
  // app/services/contract_subsidy_scope.py). Без субсидии запрос вообще не
  // делаем — список пуст (бэкенд всё равно отклонил бы contract_id без
  // субсидии, см. ensure_wish_contract_allowed).
  async function loadWishFrameworkContracts() {
    if (!wishForm.value.subsidy_id) {
      wishContractOptions.value = []
      return
    }
    wishContractLoading.value = true
    try {
      const params = new URLSearchParams()
      params.set('prefer_subsidy_id', String(wishForm.value.subsidy_id))
      params.set('only_subsidy_org', 'true')
      if (wishForm.value.contractor_id) params.set('contractor_id', String(wishForm.value.contractor_id))
      const all = await apiFetch<any[]>(`/contracts/?${params}`)
      wishContractOptions.value = (all || []).filter(c => FRAMEWORK_CONTRACT_TYPES.includes(c.contract_type))
    } catch {
      wishContractOptions.value = []
    } finally {
      wishContractLoading.value = false
    }
  }

  // Название субсидии для «ствола» дерева ФЭО (FeoTreeSelect rootLabel).
  const selectedSubsidyName = computed((): string | null =>
    ctx.subsidies.value.find(s => s.id === wishForm.value.subsidy_id)?.name ?? null
  )

  // Организация субсидии заявки — для подсказки «Средняя цена» у позиции (план
  // clever-bouncing-lantern.md, Часть 2, п.7): регион считается по МЕСТУ ПОСТАВКИ
  // этой организации, не по владельцу формы. Тот же computed, что
  // CreateOrderView.vue::currentSubsidyOrgId у закупки (Правило №6 — subsidy.org_id
  // уже приходит в списке субсидий, второй запрос не делаем).
  const selectedSubsidyOrgId = computed((): number | null =>
    ctx.subsidies.value.find(s => s.id === wishForm.value.subsidy_id)?.org_id ?? null
  )

  const eventsForSubsidy = computed(() => {
    const filtered = wishForm.value.subsidy_id
      ? ctx.events.value.filter(e => e.subsidy_id === wishForm.value.subsidy_id && (e.is_active !== false))
      : []
    const selId = wishForm.value.event_id
    if (selId && !filtered.find(e => e.id === selId)) {
      const fromAll = ctx.events.value.find(e => e.id === selId)
      if (fromAll) {
        filtered.unshift(fromAll)
      } else if ((editingWish.value as any)?.event_name) {
        filtered.unshift({
          id: selId,
          name: (editingWish.value as any).event_name,
          subsidy_id: wishForm.value.subsidy_id || 0,
          is_active: true,
        })
      }
    }
    return filtered
  })

  // FEO: динамический каскад (глубина = реальная глубина дерева, не 3 захардкоженных уровня).
  const wishFeoSelected = ref<number | null>(null)

  watch(wishFeoSelected, (newCatId, oldCatId) => {
    if (wishDialogLoading.value || !wishDialog.value || wishForm.value.feo_per_item) return
    if (newCatId === oldCatId || newCatId == null) return
    for (const it of wishForm.value.items as any[]) {
      if (!isWishItemCategoryLockedByPlan(it, true) && !it.from_plan) {
        it.feo_category_id = newCatId
        it.feo_node_id = newCatId
        if (
          it.feo_planned_item_id != null
          && editingWish.value?.source !== 'advance_report'
          && !shouldKeepPlannedItemOnCategoryChange(it)
        ) {
          const plannedRow = wishPlannedResiduals.value?.find(p => p.kind === 'planned_item' && p.id === it.feo_planned_item_id)
          const matches = plannedRow != null && (
            plannedRow.category_id === newCatId || (plannedRow.ancestor_ids || []).includes(newCatId)
          )
          if (plannedRow ? !matches : (wishPlannedResiduals.value?.length ?? 0) > 0) {
            it.feo_planned_item_id = null
            it.over_plan = false
          }
        }
      }
    }
  })

  const wishFeoPerItemDisableDialog = ref(false)
  const wishFeoPerItemDisableCount = ref(0)
  function _applySingleCategoryToNonPlanItem(it: any, targetCatId: number | null) {
    if (it.from_plan) return
    it.feo_category_id = targetCatId
    it.feo_node_id = targetCatId
    if (
      it.feo_planned_item_id != null
      && editingWish.value?.source !== 'advance_report'
      && !shouldKeepPlannedItemOnCategoryChange(it)
    ) {
      const plannedRow = wishPlannedResiduals.value?.find(p => p.kind === 'planned_item' && p.id === it.feo_planned_item_id)
      const matches = plannedRow != null && targetCatId != null && (
        plannedRow.category_id === targetCatId || (plannedRow.ancestor_ids || []).includes(targetCatId)
      )
      if (plannedRow ? !matches : (wishPlannedResiduals.value?.length ?? 0) > 0) {
        it.feo_planned_item_id = null
        it.over_plan = false
      }
    }
  }
  function onWishFeoPerItemChange(val: boolean | null) {
    if (val) {
      if (wishFeoSelected.value != null) {
        for (const it of wishForm.value.items as any[]) {
          if (it.feo_category_id == null) it.feo_category_id = wishFeoSelected.value
        }
      }
      return // включение — безопасно, ничего подтверждать не нужно
    }
    const relevantItems = (wishForm.value.items as any[])
      .filter((it) => (it.item_name || '').toString().trim() || Number(it.total_price) || Number(it.quantity))
    const distinctCats = new Set(
      relevantItems.map((it) => it.feo_category_id).filter((id) => id != null)
    )
    if (distinctCats.size > 1) {
      wishFeoPerItemDisableCount.value = distinctCats.size
      wishFeoPerItemDisableDialog.value = true
      wishForm.value.feo_per_item = true // держим тумблер включённым, пока владелец не подтвердит
      return
    }
    if (distinctCats.size === 1) {
      const onlyCatId = distinctCats.values().next().value as number
      wishFeoSelected.value = onlyCatId
      for (const it of wishForm.value.items as any[]) {
        _applySingleCategoryToNonPlanItem(it, onlyCatId)
      }
    } else if (wishFeoSelected.value != null) {
      for (const it of wishForm.value.items as any[]) {
        _applySingleCategoryToNonPlanItem(it, wishFeoSelected.value)
      }
    }
  }
  function cancelWishFeoPerItemDisable() {
    wishForm.value.feo_per_item = true
    wishFeoPerItemDisableDialog.value = false
  }
  function confirmWishFeoPerItemDisable() {
    for (const it of wishForm.value.items as any[]) {
      _applySingleCategoryToNonPlanItem(it, wishFeoSelected.value ?? null)
    }
    wishForm.value.feo_per_item = false
    wishFeoPerItemDisableDialog.value = false
  }

  const orgMembers = ref<import('./wishTypes').User[]>([])
  async function loadOrgMembers(sid: number | null) {
    orgMembers.value = []
    if (!sid) return
    try {
      orgMembers.value = await apiFetch<import('./wishTypes').User[]>(`/users/?subsidy_id=${sid}`)
    } catch { orgMembers.value = [] }
  }
  const orgUsers = computed(() => {
    if (!wishForm.value.subsidy_id) return ctx.users.value
    if (orgMembers.value.length) return orgMembers.value
    return ctx.users.value
  })

  // «На чьё имя заявка» (Wish.assigned_to) — только штат организации
  // субсидии заявки (Правило владельца, 22.10.2026; бэкенд проверяет то же
  // самое при сохранении — app/services/service_note_people.py::
  // assert_wish_assigned_to_in_staff). Тот же эндпоинт, что у списка «Кому»
  // служебки закупки (CreateOrderView.vue::loadStaffUsers), с staff_only=1.
  const staffMembers = ref<import('./wishTypes').User[]>([])
  async function loadStaffMembers(sid: number | null) {
    staffMembers.value = []
    if (!sid) return
    try {
      staffMembers.value = await apiFetch<import('./wishTypes').User[]>(`/users/?subsidy_id=${sid}&staff_only=1`)
    } catch { staffMembers.value = [] }
  }
  // Без субсидии — прежний общий список (orgUsers); текущее значение,
  // которого нет в штате (старые заявки), подмешиваем отдельно, не выбрасываем —
  // иначе v-autocomplete не найдёт объект для отображения уже выбранного.
  const staffUsers = computed(() => {
    if (!wishForm.value.subsidy_id) return ctx.users.value
    const base = staffMembers.value.length ? staffMembers.value : orgUsers.value
    const current = wishForm.value.assigned_to
    if (current && !base.find((u: any) => u.id === current)) {
      const fallback = ctx.users.value.find((u: any) => u.id === current) || orgMembers.value.find((u: any) => u.id === current)
      if (fallback) return [fallback, ...base]
    }
    return base
  })

  // Должность сотрудника: per-org → fallback на legacy User.position/department
  function resolveUserPosition(u: any): string {
    if (!u) return ''
    const targetOrgId = ctx.subsidies.value.find(s => s.id === wishForm.value.subsidy_id)?.org_id
    if (targetOrgId && Array.isArray(u.organizations)) {
      const match = u.organizations.find((o: any) => o.org_id === targetOrgId || o.id === targetOrgId)
      if (match?.position) return match.position
    }
    return u.position || u.department || ''
  }

  // Task 2 (сессия 2026-08-17): предзаполнение ContractorPicker при открытии карточки.
  const wishContractorInitial = computed(() => {
    const id = wishForm.value.contractor_id
    if (!id) return null
    const name = editingWish.value?.contractor_display_name || `Контрагент #${id}`
    return { id, name }
  })
  function onWishContractorSelect(c: { id: number; name: string } | null) {
    if (c) wishForm.value.contractor_name = ''
  }

  // Владелец, 2026-09-30: правое поле контрагента — v-combobox с подсказками
  // из orgUsers (для авансовых отчётов контрагент чаще всего сотрудник, а
  // выбрать его было нельзя). При выборе сотрудника из списка v-combobox
  // отдаёт весь объект User (item-value не задан — своего "value" у User нет);
  // в contractor_name пишем его ПОЛНОЕ full_name (не короткое имя для
  // документов и не объект). Свободный текст остаётся строкой как раньше —
  // contractor_name был и остаётся простой строкой (payload/автосейв/PATCH
  // не трогаем, ПРАВИЛО №6 — второй источник для contractor_name не заводим).
  function onContractorNameInput(val: unknown) {
    if (val && typeof val === 'object') {
      wishForm.value.contractor_name = (val as any).full_name || ''
    } else {
      wishForm.value.contractor_name = (val as string) || ''
    }
  }

  // Авансовый отчёт (editingWish.source === 'advance_report'): дерево выбора
  // категории ФЭО не должно фильтроваться по «есть план/бюджет» — см. докстринг
  // includeUnfunded в useFeoLeaves.ts/useFeoTreeNodes.ts (жалоба владельца
  // 2026-10-06, субсидия «ФАДМ 2026_2»: план исторически занесён импортом на
  // родительский узел, дети-листья без собственного плана пропадали из дерева,
  // хотя позиция авансового не требует существующей плановой записи — плановая
  // создаётся автоматически под выбранную категорию).
  const wishIsAdvanceReport = computed(() => editingWish.value?.source === 'advance_report')

  // ФЭО-дерево субсидии (узлы + листья с бюджетами) — объявлено ПОСЛЕ wishForm (TDZ)
  const { feoLeaves: wishFeoLeaves, feoNodes: wishFeoNodes } = useFeoLeaves({
    subsidyId: computed(() => wishForm.value.subsidy_id),
    includeUnfunded: wishIsAdvanceReport,
  })
  const { feoTreeNodes: wishFeoTreeNodes, rawNodes: wishFeoTreeRawNodes } = useFeoTreeNodes(
    computed(() => wishForm.value.subsidy_id),
    computed(() => wishFeoSelected.value),
    wishIsAdvanceReport,
  )
  const { nodeAmounts: wishNodeAmounts } = useFeoNodeAmounts({
    subsidyId: computed(() => wishForm.value.subsidy_id),
  })

  function collectFeoDescendantIds(rootId: number): Set<number> {
    const childrenByParent = new Map<number, number[]>()
    for (const n of wishFeoNodes.value) {
      if (n.parent_id != null) {
        const arr = childrenByParent.get(n.parent_id) || []
        arr.push(n.id)
        childrenByParent.set(n.parent_id, arr)
      }
    }
    const result = new Set<number>()
    const stack = [rootId]
    while (stack.length) {
      const id = stack.pop() as number
      for (const childId of childrenByParent.get(id) || []) {
        if (!result.has(childId)) {
          result.add(childId)
          stack.push(childId)
        }
      }
    }
    return result
  }
  const wishFeoBranchHasPlannedItems = computed((): boolean => {
    const items = (wishForm.value.items as any[]).filter(
      (it) => (it.item_name || '').toString().trim() || Number(it.total_price) || Number(it.quantity)
    )
    const catIds = new Set<number>()
    for (const it of items) {
      const cid = it.feo_category_id ?? wishFeoSelected.value
      if (cid != null) catIds.add(cid)
    }
    for (const cid of catIds) {
      const ids = collectFeoDescendantIds(cid)
      ids.add(cid)
      if (wishPlannedResiduals.value.some(r => ids.has(r.category_id))) return true
    }
    return false
  })

  const {
    plannedResiduals: wishPlannedResiduals,
    plannedByCategory: wishPlannedByCategory,
    reloadPlanned: reloadWishPlanned,
  } = useFeoPlannedResiduals({
    subsidyId: computed(() => wishForm.value.subsidy_id),
    excludeWishId: computed(() => editingWishId.value),
  })

  async function onWishPlannedItemCreated() {
    await reloadWishPlanned()
  }

  const wishFeoStale = computed(() => {
    const id = wishFeoSelected.value
    return !!id && wishFeoNodes.value.length > 0 && !wishFeoNodes.value.some(n => n.id === id)
  })

  // Единый источник «категория/позиция дошла до конечного уровня» (владелец,
  // приёмка заявки №544, 2026-09-20): раньше «конечная» означало ИСКЛЮЧИТЕЛЬНО
  // node.is_leaf — но план закупок допускает плановые позиции ПРЯМО на
  // направлении (не листе, у которого есть подкатегории, см. чек-лист п.6
  // «позиции на направлении»). Категория с собственными плановыми позициями
  // (wishPlannedByCategory.has(catId)) — валидная «конечная» для позиции,
  // привязанной к одной из них; позиция с уже выбранным feo_planned_item_id
  // корректна всегда, категория берётся от самой плановой позиции и её
  // «нелистовость» вообще не проверяется. ЕДИНСТВЕННОЕ место этой проверки —
  // используется и submit-валидацией (saveWish → wishFeoCategoryMissing), и
  // стрелками (highlightMissingFeoCategory), и алертом в WishFormDialog.vue —
  // второй копии этой логики в проекте нет (ПРАВИЛО №6).
  function itemHasFinalFeoCategory(item: any, catId: number | null): boolean {
    if (catId == null) return false
    const isAdv = editingWish.value?.source === 'advance_report'
    if (!isAdv && item?.feo_planned_item_id != null) return true
    const node = wishFeoNodes.value.find(n => n.id === catId)
    if (!node) return true // узел не найден (устарел/удалён) — не считаем это «незаполненной категорией»
    if (isAdv && editingWish.value?.status === 'submitted' && (node.name || '').trim().toLowerCase().startsWith('не определена')) {
      return false
    }
    if (node.is_leaf) return true
    return !isAdv && wishPlannedByCategory.value.has(catId)
  }

  const wishItemsMissingFeoCategory = computed(() => {
    const items = (wishForm.value.items as any[]).filter(
      (it) => (it.item_name || '').toString().trim() || Number(it.total_price) || Number(it.quantity)
    )
    if (!items.length) return [] as any[]
    if (!wishForm.value.feo_per_item) {
      const catId = wishFeoSelected.value
      // Дефект (прод, заявка №76, 2026-09-20): при пустой шапке (feo_category_id
      // заголовка = null) старая проверка считала БЕЗ КАТЕГОРИИ все позиции разом,
      // даже когда каждая позиция уже несёт свою feo_category_id (заявка создана
      // из плана с несколькими категориями, но feo_per_item не выставлен — см.
      // openEditDialog ниже, который теперь чинит это при открытии). Здесь —
      // защита на случай, если синхронизация выше почему-то не сработала: при
      // пустой шапке позицию считаем «без категории» только если И у неё самой
      // feo_category_id пуст, а не автоматом всех.
      if (catId == null) {
        return items.filter((it: any) => it.feo_category_id == null)
      }
      return items.filter((it: any) => !itemHasFinalFeoCategory(it, catId))
    }
    return items.filter((it) => !itemHasFinalFeoCategory(it, it.feo_category_id ?? wishFeoSelected.value))
  })
  const wishFeoCategoryMissing = computed(() => wishItemsMissingFeoCategory.value.length > 0)
  // Единственное место, решающее «какое поле виновато» — см.
  // wishFeoMissingTarget.ts (ПРАВИЛО №6). Алерт в WishFormDialog.vue, тултип
  // кнопок (wishFeoCategoryMissingTooltip) и подсветка (highlightMissingFeoCategory)
  // ВСЕ берут текст/цель отсюда, второй копии логики в проекте нет.
  const wishFeoMissingTarget = computed(() =>
    resolveWishFeoMissingTarget({
      subsidyId: wishForm.value.subsidy_id,
      feoPerItem: !!wishForm.value.feo_per_item,
      firstMissingItem: wishItemsMissingFeoCategory.value[0] ?? null,
    })
  )
  const wishFeoCategoryMissingTooltip = computed(() => wishFeoMissingTarget.value.tooltip)
  const wishItemsWithStaleFeoCategory = computed(() => {
    if (!wishFeoNodes.value.length) return [] as any[]
    const items = (wishForm.value.items as any[]).filter(
      (it) => (it.item_name || '').toString().trim() || Number(it.total_price) || Number(it.quantity)
    )
    return items.filter((it) => it.feo_category_id != null && !wishFeoNodes.value.some(n => n.id === it.feo_category_id))
  })

  // «Не определена» — парковка категории заявки (вызывается из @pick-unallocated каскада)
  async function pickWishUnallocated(parentId: number | null) {
    const sid = wishForm.value.subsidy_id
    if (!sid) return
    try {
      const body: Record<string, unknown> = { subsidy_id: sid }
      if (parentId != null) body.parent_id = parentId
      const cat = await apiFetch<{ id: number; name: string; parent_id?: number | null }>('/feo-categories/unallocated', {
        method: 'POST',
        body: JSON.stringify(body),
      })
      // Добавить в wishFeoNodes если отсутствует, пометив родителя not-leaf
      if (!wishFeoNodes.value.find(n => n.id === cat.id)) {
        const parentNode = cat.parent_id != null ? wishFeoNodes.value.find(n => n.id === cat.parent_id) : null
        const newNode = { id: cat.id, name: cat.name, parent_id: cat.parent_id ?? null, level: parentNode ? parentNode.level + 1 : 1, is_leaf: true } as any
        const updated = [...wishFeoNodes.value, newNode]
        if (cat.parent_id != null) {
          const pi = updated.findIndex(n => n.id === cat.parent_id)
          if (pi !== -1) updated[pi] = { ...updated[pi], is_leaf: false }
        }
        wishFeoNodes.value = updated
      }
      // Тот же псевдо-узел — в rawNodes composable'а useFeoTreeNodes (источник шапочного
      // FeoTreeSelect, :nodes="wishFeoTreeNodes"): без этого дерево не знает о только что
      // созданной категории «Не определена» и не может отрисовать её как выбранную.
      if (!wishFeoTreeRawNodes.value.find(n => n.id === cat.id)) {
        const parentRawNode = cat.parent_id != null ? wishFeoTreeRawNodes.value.find(n => n.id === cat.parent_id) : null
        const newRawNode = { id: cat.id, name: cat.name, parent_id: cat.parent_id ?? null, level: parentRawNode ? parentRawNode.level + 1 : 1, is_leaf: true } as any
        const updatedRaw = [...wishFeoTreeRawNodes.value, newRawNode]
        if (cat.parent_id != null) {
          const pi = updatedRaw.findIndex(n => n.id === cat.parent_id)
          if (pi !== -1) updatedRaw[pi] = { ...updatedRaw[pi], is_leaf: false }
        }
        wishFeoTreeRawNodes.value = updatedRaw
      }
      wishFeoSelected.value = cat.id
    } catch (e: any) {
      showSnack(e?.payload?.message || e?.message || 'Ошибка получения категории «Не определена»', 'error')
    }
  }

  // Владелец, 2026-08-13: чип «в закупке иначе» — расхождение позиции заявки с
  // сопоставленной позицией закупки (категория ФЭО/кол-во/цена).
  function moneyRoundedEq(a: number | null | undefined, b: number | null | undefined): boolean {
    if (a == null || b == null) return true
    return Math.round(Number(a) * 100) === Math.round(Number(b) * 100)
  }
  function itemDiscrepancy(item: any): { lines: string[] } | null {
    const pm = item?.purchase_match
    if (!pm || pm.match_method === 'item_name_ambiguous') return null
    const lines: string[] = []
    const ownCategoryId = item.feo_category_id ?? wishFeoSelected.value
    if (pm.feo_category_id != null && ownCategoryId != null && pm.feo_category_id !== ownCategoryId) {
      const ownName = ctx.feoCategoryNameById(ownCategoryId) || '—'
      const purchName = pm.feo_category_name || ctx.feoCategoryNameById(pm.feo_category_id) || '—'
      lines.push(`категория: «${ownName}» → «${purchName}»`)
    }
    if (pm.quantity != null && item.quantity != null && !moneyRoundedEq(item.quantity, pm.quantity)) {
      lines.push(`количество: ${item.quantity} → ${pm.quantity}`)
    }
    if (pm.unit_price != null && item.unit_price != null && !moneyRoundedEq(item.unit_price, pm.unit_price)) {
      lines.push(`цена: ${ctx.formatMoney(item.unit_price)} → ${ctx.formatMoney(pm.unit_price)}`)
    }
    if (!lines.length) return null
    return { lines }
  }
  // Есть что показать построчно: остановлена / расхождение / неоднозначный двойник
  function wishItemStatus(item: any): boolean {
    const pm = item?.purchase_match
    if (!pm) return false
    if (pm.purchase_stopped_at) return true
    if (pm.match_method === 'item_name_ambiguous') return true
    return !!itemDiscrepancy(item)
  }

  // Цель подсветки берётся из wishFeoMissingTarget (resolveWishFeoMissingTarget,
  // wishFeoMissingTarget.ts) — субсидия / само поле категории в шапке / строка
  // конкретной позиции, НЕ всегда data-field="feo_category" (см. комментарий
  // там же про жалобу владельца 2026-10-26: стрелка в пустую рамку указывала
  // на край таблицы позиций).
  //
  // Координатор (2026-10-26, повторная проверка): для kind='category' целью
  // должно быть САМО поле выбора (data-field="feo_category_select" внутри
  // FeoTreeSelect.vue), а не вся рамка data-field="feo_category" (подпись +
  // алерт + поле) — ValidationArrows.vue целится в вертикальный ЦЕНТР цели,
  // у высокой рамки это пустая зона у кнопки «Импорт из файла» строкой ниже
  // поля, а не само поле. Внутренний data-field ищем ВНУТРИ внешней рамки —
  // она всё ещё нужна как fallback, если дерева нет в DOM (например, рамка
  // сейчас показывает только алерт про устаревшую категорию).
  //
  // Координатор (2026-10-26, третья проверка): для kind='item' целью тоже
  // должно быть САМО поле категории позиции (data-field="item-feo-category-
  // select-<uid>", ItemsTableFlat.vue — отдельная feo-attrs-row ПОД основной
  // строкой), а НЕ весь item-row-<uid> — тот id висит на верхней строке
  // товара с иконкой корзины удаления, стрелка туда опасна (клик удалит
  // позицию). item-row-<uid> остаётся fallback-целью для scrollIntoView,
  // если узкое поле ещё не в DOM (строка свёрнута/виртуализирована) —
  // после скролла к строке повторно ищем узкое поле.
  function highlightMissingFeoCategory() {
    const formEl = wishFormRef.value?.$el as HTMLElement | undefined
    if (!formEl) return
    const t = wishFeoMissingTarget.value
    let target: HTMLElement | null = null
    let pulseClass = 'wish-date-missing-pulse'
    if (t.kind === 'subsidy') {
      target = formEl.querySelector('[data-field="subsidy_id"]') as HTMLElement | null
    } else if (t.kind === 'item') {
      const selectField = document.querySelector(`[data-field="item-feo-category-select-${t.uid}"]`) as HTMLElement | null
      target = selectField || document.getElementById(`item-row-${t.uid}`)
      pulseClass = 'plan-bulk-row-pulse'
    } else {
      target = (formEl.querySelector('[data-field="feo_category"] [data-field="feo_category_select"]')
        || formEl.querySelector('[data-field="feo_category"]')) as HTMLElement | null
    }
    if (!target) return
    target.scrollIntoView({ behavior: 'smooth', block: 'center' })
    target.classList.add(pulseClass)
    setTimeout(() => target!.classList.remove(pulseClass), 3000)
    if (t.kind === 'subsidy') {
      const input = target.querySelector('input') as HTMLInputElement | null
      setTimeout(() => input?.focus(), 400)
    }
    pointArrowsTo([target])
  }
  function highlightMissingApprovers() {
    const formEl = wishFormRef.value?.$el as HTMLElement | undefined
    const target = formEl?.querySelector('[data-field="approvers"]') as HTMLElement | null
    if (!target) return
    target.scrollIntoView({ behavior: 'smooth', block: 'center' })
    target.classList.add('wish-date-missing-pulse')
    setTimeout(() => target.classList.remove('wish-date-missing-pulse'), 3000)
    pointArrowsTo([target])
  }
  function focusApproversField() {
    const formEl = wishFormRef.value?.$el as HTMLElement | undefined
    const target = formEl?.querySelector('[data-field="approvers"]') as HTMLElement | null
    if (!target) return
    target.scrollIntoView({ behavior: 'smooth', block: 'center' })
    const input = target.querySelector('input') as HTMLInputElement | null
    input?.focus()
  }
  async function onAddApproversClick() {
    if (editingWishId.value) { focusApproversField(); return }
    const ok = await saveWish(false)
    if (!ok) return
    await nextTick()
    focusApproversField()
  }

  // Phase 31-07: Undo/Redo for wish edit form
  const undoRedoWish = useUndoRedo(wishForm as any)
  let _wishPendingBlur: { field: string; before: unknown } | null = null
  const _wishFocusinHandler = (e: FocusEvent) => {
    const t = e.target as HTMLElement | null
    if (!t) return
    const field = t.dataset?.field || (t.closest('[data-field]') as HTMLElement | null)?.dataset?.field
    if (!field) return
    _wishPendingBlur = { field, before: (wishForm.value as any)[field] }
  }
  const _wishFocusoutHandler = (e: FocusEvent) => {
    if (!_wishPendingBlur) return
    const t = e.target as HTMLElement | null
    if (!t) return
    const field = t.dataset?.field || (t.closest('[data-field]') as HTMLElement | null)?.dataset?.field
    if (field && field === _wishPendingBlur.field) {
      undoRedoWish.push(field, _wishPendingBlur.before, (wishForm.value as any)[field])
    }
    _wishPendingBlur = null
  }
  onMounted(() => {
    document.addEventListener('focusin', _wishFocusinHandler, true)
    document.addEventListener('focusout', _wishFocusoutHandler, true)
  })
  onBeforeUnmount(() => {
    document.removeEventListener('focusin', _wishFocusinHandler, true)
    document.removeEventListener('focusout', _wishFocusoutHandler, true)
  })

  watch(() => wishForm.value.subsidy_id, (sid) => { loadOrgMembers(sid); loadStaffMembers(sid) }, { immediate: true })
  // Договор заявки: «сначала договоры этой субсидии и выбранного контрагента»
  // (владелец, 12.10.2026) — тот же бэкенд-приём ранжирования (prefer_subsidy_id),
  // что уже используется в useFrameworkContracts.ts для закупок. Перезагружаем
  // список при смене субсидии/контрагента, пока карточка открыта.
  watch([() => wishForm.value.subsidy_id, () => wishForm.value.contractor_id], () => {
    if (wishDialog.value) loadWishFrameworkContracts()
  })

  // Авто-синхронизация: включаем режим per-item только если у позиций реально
  // различаются категории или есть позиция из плана (from_plan) с отличной от шапки категорией.
  // Наличие feo_planned_item_id в одной категории НЕ переключает тумблер.
  watch(
    () => (wishForm.value.items as any[]).map(i => `${i.feo_planned_item_id ?? ''}:${i.feo_category_id ?? ''}:${i.from_plan ? '1' : '0'}`).join(','),
    () => {
      if (wishDialogLoading.value || !wishDialog.value) return
      const items = wishForm.value.items as any[]
      if (!items.length) return
      const isAdv = editingWish.value?.source === 'advance_report'
      const distinctCats = new Set(items.map(i => i.feo_category_id).filter(id => id != null))
      const hasDifferentFromPlan = !isAdv && wishFeoSelected.value != null && items.some(
        i => i.from_plan && i.feo_category_id != null && i.feo_category_id !== wishFeoSelected.value,
      )
      if (distinctCats.size > 1 || hasDifferentFromPlan) {
        if (!wishForm.value.feo_per_item) {
          wishForm.value.feo_per_item = true
        }
      }
      if (!wishForm.value.feo_per_item && wishFeoSelected.value == null && distinctCats.size === 1) {
        wishFeoSelected.value = distinctCats.values().next().value as number
      }
    }
  )

  const totalNmck = computed(() =>
    wishForm.value.items.reduce((sum, i) => sum + (i.total_price || 0), 0)
  )

  function onSubsidyChange() {
    wishFeoSelected.value = null
    wishForm.value.assigned_to = null
    wishForm.value.event_id = null
  }

  const isWishEditable = computed(() => {
    if (!editingWishId.value) return true
    const status = (wishForm.value as any).status || 'draft'
    if (['draft', 'rejected'].includes(status)) return true
    if (['approved', 'converted'].includes(status)) return !editingWish.value?.contracted_locked
    return false
  })
  const isDialogAssignee = computed(() =>
    !!editingWish.value && editingWish.value.assigned_to === currentUserId
  )
  const isDialogCreator = computed(() =>
    !!editingWish.value && editingWish.value.created_by === currentUserId
  )
  const canAssigneeAct = computed(() =>
    !!editingWish.value
    && editingWish.value.status === 'submitted'
    && (isDialogAssignee.value || isAdmin.value)
  )
  // Согласующий из цепочки — заполняется извне (useWishApprovers), см. setIsChainApprover.
  const _isChainApproverRef = ref(false)
  const isChainApprover = computed(() => _isChainApproverRef.value)
  function setIsChainApprover(v: boolean) { _isChainApproverRef.value = v }

  // Владелец (2026-09-16): «согласующий не может привести позиции к плану» —
  // на этапе согласования решать по заявке (менять ФЭО/одобрять/отклонять) вправе
  // тот же круг людей, что и бэкенд пускает в POST /wishes/{id}/approve|reject
  // (wish_transitions.py: MANAGER_ROLES или assigned_to) плюс участник явной
  // цепочки согласования (wish_approvals) — единая формулировка, используется
  // и здесь, и в панели ручного добавления согласующих (WishFormDialog.vue:794),
  // чтобы не разъезжаться (ПРАВИЛО №6).
  const canDecideWish = computed(() =>
    !!editingWish.value
    && editingWish.value.status === 'submitted'
    && (
      isChainApprover.value
      || ctx.isManagerOrAdmin.value
      || editingWish.value.assigned_to === currentUserId
    )
  )
  const canEditWishFeo = computed(() =>
    can(ACTIONS.WISH_EDIT_FEO!)
    && (canAssigneeAct.value || canDecideWish.value)
  )
  // Владелец (30.09, уточнение к заявке №92): «Это должно быть ОТДЕЛЬНОЕ
  // разрешение в ролях — кому можно отменять необходимость ТЗ» — отдельное
  // от права решать по заявке вообще (canDecideWish/canAssigneeAct). Галочка
  // «Без ТЗ» видна, только если оба условия верны; бэкенд проверяет то же
  // самое право (purchase.tz_waive) в wish_transitions.py::approve_wish и
  // wish_approvals.py::decide_wish_approval — see permission_seeds.py.
  const canWaiveTz = computed(() => can(ACTIONS.PURCHASE_TZ_WAIVE!))
  const canManageWaitingFunds = computed(() =>
    ctx.isManagerOrAdmin.value || can(ACTIONS.WISH_WAITING_FUNDS!)
  )
  const canEditAssignee = computed(() =>
    !!editingWish.value
    && ['submitted', 'approved'].includes(editingWish.value.status)
    && (ctx.isManagerOrAdmin.value || isChainApprover.value || editingWish.value.assigned_to === currentUserId)
  )

  function resetForm() {
    serverFieldErrors.value = {}
    wishForm.value = {
      title: '',
      subsidy_id: null,
      feo_category_id: null,
      assigned_to: null,
      event_id: null,
      justification: '',
      priority: 'medium',
      desired_date: '',
      items: [],
      status: 'draft',
      executor_id: null,
      execution_deadline: '',
      vat_mode: 'uniform',
      vat_applicable: null,
      vat_rate: null,
      vat_exemption_article: '',
      tz_vat_on_top: false,
      contractor_id: null,
      contractor_name: '',
      feo_per_item: false,
      contract_form: null,
      contract_id: null,
    }
    wishFeoSelected.value = null
    wishDateMode.value = 'common'
    wishContractOptions.value = []
  }

  function openCreateDialog() {
    ctx.clearStaleSuccessToasts()
    editingWishId.value = null
    editingWish.value = null
    resetForm()
    undoRedoWish.clear() // Phase 31-07: fresh stack per dialog open
    wishDialog.value = true
    loadWishFrameworkContracts()
  }

  async function openEditDialog(wish: Wish, hooks?: OpenEditHooks) {
    ctx.clearStaleSuccessToasts()
    undoRedoWish.clear() // Phase 31-07: fresh stack per dialog open
    editingWishId.value = wish.id
    editingWish.value = wish
    resetForm()
    wishForm.value.title = wish.title || ''
    wishForm.value.subsidy_id = wish.subsidy_id ?? null
    loadOrgMembers(wishForm.value.subsidy_id)
    loadStaffMembers(wishForm.value.subsidy_id)
    wishForm.value.feo_category_id = wish.feo_category_id ?? null
    wishForm.value.assigned_to = wish.assigned_to ?? null
    wishForm.value.event_id = (wish as any).event_id ?? null
    wishForm.value.executor_id = (wish as any).executor_id ?? null
    wishForm.value.execution_deadline = (wish as any).execution_deadline ? String((wish as any).execution_deadline).slice(0, 10) : ''
    wishForm.value.justification = wish.justification || ''
    wishForm.value.priority = wish.priority || 'medium'
    wishForm.value.desired_date = wish.desired_date || ''
    wishForm.value.status = wish.status || 'draft'
    wishForm.value.vat_mode = (wish as any).vat_mode || 'uniform'
    wishForm.value.vat_applicable = (wish as any).vat_applicable === undefined ? null : (wish as any).vat_applicable
    wishForm.value.vat_rate = (wish as any).vat_rate ?? null
    wishForm.value.vat_exemption_article = (wish as any).vat_exemption_article || ''
    wishForm.value.tz_vat_on_top = (wish as any).tz_vat_on_top ?? false
    wishForm.value.contractor_id = (wish as any).contractor_id ?? null
    wishForm.value.contractor_name = (wish as any).contractor_name || ''
    wishForm.value.feo_per_item = (wish as any).feo_per_item ?? false
    wishForm.value.contract_form = (wish as any).contract_form ?? null
    wishForm.value.contract_id = (wish as any).contract_id ?? null
    loadWishFrameworkContracts()

    wishFeoSelected.value = wish.feo_category_id ?? null

    // Открываем диалог СРАЗУ после синхронного заполнения формы — пользователь
    // видит окно мгновенно, а тяжёлая загрузка позиций идёт под спиннером.
    wishDialog.value = true
    wishDialogLoading.value = true

    try {
      let rawItems: any[] = []
      try {
        const fresh = await apiFetch<any>(`/wishes/${wish.id}`)
        if (Array.isArray(fresh?.items)) rawItems = fresh.items
        if (editingWish.value && editingWish.value.id === wish.id) {
          // Прод 05.10, заявка №113: список (строка wish) мог устареть между
          // загрузкой вкладки и открытием карточки (другой согласующий успел
          // решить) — шапочные поля, которые окно показывает (статус, кто
          // согласовал/отклонил, причина, закупка, режим согласования), берём
          // из СВЕЖЕГО ответа, а не из строки списка.
          editingWish.value = {
            ...editingWish.value,
            contracted_locked: fresh?.contracted_locked,
            contracted_locked_reason: fresh?.contracted_locked_reason,
            source: fresh?.source,
            status: fresh?.status ?? editingWish.value.status,
            approved_by: fresh?.approved_by,
            rejected_by: fresh?.rejected_by,
            rejected_at: fresh?.rejected_at,
            rejected_by_name: fresh?.rejected_by_name,
            rejection_reason: fresh?.rejection_reason,
            purchase_id: fresh?.purchase_id,
            purchases: fresh?.purchases,
            approval_mode: fresh?.approval_mode,
            // заявка №115, 06.10: баннер превышения плана ФЭО не появлялся при
            // открытии карточки — поле не копировалось из свежего ответа.
            tz_over_plan_warnings: fresh?.tz_over_plan_warnings ?? [],
          }
          if (fresh?.status) wishForm.value.status = fresh.status
          if (fresh?.executor_id !== undefined) wishForm.value.executor_id = fresh.executor_id ?? null
          if (fresh?.execution_deadline !== undefined) {
            wishForm.value.execution_deadline = fresh.execution_deadline ? String(fresh.execution_deadline).slice(0, 10) : ''
          }
        }
      } catch {}
      if (!rawItems.length && Array.isArray((wish as any).items) && (wish as any).items.length > 0) {
        rawItems = (wish as any).items
      }

      // Перф (прод, заявка №76, 2026-09-20): раньше здесь грузился ВЕСЬ каталог
      // товаров (`/products/?limit=10000`, ~4,4 МБ) ради backfill'а product_id
      // по имени и фото/цены позиций — на каждое открытие карточки заявки, и это
      // был ВТОРОЙ полный фетч каталога (первый — PurchaseItemsEditor.vue::
      // onMounted → useItemsCatalog.ts::loadProducts, тоже убран в эту сессию).
      // Контракт GET /wishes/{id} (бэкенд-агент, эта же сессия) теперь отдаёт
      // сам: product_id уже дозаполнен по имени сервером, плюс has_photo/
      // photo_url/photo_link/price_* прямо на каждой позиции — клиенту каталог
      // целиком больше не нужен вовсе.
      wishForm.value.items = rawItems.map((i: any) => {
        return {
          id: i.id ?? null,
          product_id: i.product_id ?? null,
          item_name: i.item_name || '',
          item_type: i.item_type || 'товар',
          quantity: i.quantity != null ? Number(i.quantity) : null,
          unit: normalizeOkeiUnit(i.unit),
          unit_price: i.unit_price != null ? Number(i.unit_price) : null,
          total_price: i.total_price != null ? Number(i.total_price) : null,
          country_origin: i.country_origin || 'РФ',
          feo_category_id: i.feo_category_id ?? null,
          feo_planned_item_id: i.feo_planned_item_id ?? null,
          over_plan: i.over_plan ?? false,
          vat_rate: i.vat_rate ?? null,
          vat_on_top: i.vat_on_top ?? null,
          needed_date: i.needed_date ?? null,
          // item-forms-accommodation-transport.md: спец-поля формы («Проживание»/
          // «Перевозки автобусом»/«Питание») — без этого поля перезагрузка карточки
          // заявки стирала бы уже введённые значения (mirrors CreateOrderView.vue
          // items-loading map, extra_attrs: i.extra_attrs || {}).
          extra_attrs: i.extra_attrs || {},
          // «Проживание и питание»: выбор формы ЭТОЙ строки (mirrors
          // extra_attrs выше) — без него перезагрузка заявки теряла бы, какую
          // форму (проживание/питание) выбрал пользователь для строки.
          item_form: i.item_form ?? null,
          target_column_key: i.target_column_key ?? null,
          from_plan: i.from_plan ?? false,
          planned_item_auto_created: i.planned_item_auto_created ?? false,
          purchase_match: i.purchase_match ?? null,
          // Своё ТЗ позиции (владелец, 14.10.2026, план item-tz-description.md,
          // Этап Б) — ЕДИНСТВЕННЫЙ источник, который реально сохраняется на
          // сервер (см. buildWishPayload ниже — это поле не вырезается из
          // payload). Пусто ⇒ действует каталожное (см. _description — тогда
          // оно равно i.description, т.к. WishItemOut.description уже
          // effective_item_tz, см. wish_serializers.py).
          tz_description: i.tz_description ?? null,
          // productPhotoSrc (ПРАВИЛО №6) — прямо из полей позиции, отданных
          // GET /wishes/{id} (has_photo/photo_url/photo_link), без похода за
          // самим товаром в каталог.
          _photo_url: i.product_id != null
            ? productPhotoSrc({ id: i.product_id, has_photo: i.has_photo, photo_url: i.photo_url, photo_link: i.photo_link })
            : undefined,
          // Описание товара приходит в снимке позиции GET /wishes/{id}
          // (app/services/wish_serializers.py::_attach_item_product_snapshot,
          // поля description/description_44fz) — раньше бралось из полного
          // каталога, теперь без похода за каталогом; читает WishTzSection.vue.
          // ТОЛЬКО подсказка «из каталога» (см. tz_description выше) — сама НЕ
          // сохраняется (вырезается из payload ниже, как и раньше).
          _description: i.description ?? undefined,
          _description_44fz: i.description_44fz ?? undefined,
          _price_meta: i.product_id != null ? {
            price_updated_at: i.price_updated_at ?? null,
            price_source: i.price_source ?? null,
            price_source_ref: i.price_source_ref ?? null,
            price_freshness: i.price_freshness ?? null,
          } : null,
        }
      }) as any
      if (wishFeoSelected.value != null) {
        for (const it of wishForm.value.items as any[]) {
          if (it.feo_category_id == null) it.feo_category_id = wishFeoSelected.value
        }
      } else if (!wishForm.value.feo_per_item) {
        const distinctItemCats = new Set(
          (wishForm.value.items as any[]).map(it => it.feo_category_id).filter(id => id != null)
        )
        if (distinctItemCats.size > 1) {
          wishForm.value.feo_per_item = true
        } else if (distinctItemCats.size === 1) {
          wishFeoSelected.value = distinctItemCats.values().next().value as number
        }
      }

      wishDateMode.value = (wishForm.value.items as any[]).some(it => it.needed_date) ? 'per_item' : 'common'
      await hooks?.afterItemsFilled?.()
    } finally {
      wishDialogLoading.value = false
    }
  }

  const wishFormSavedSnapshot = ref<string>('')

  function buildWishPayload() {
    const isAdv = editingWish.value?.source === 'advance_report'
    const meaningfulItems = (wishForm.value.items as any[]).filter(
      (it: any) => (it.item_name || '').toString().trim() || Number(it.total_price) || Number(it.quantity),
    )
    const distinctCats = new Set(
      meaningfulItems.map((i: any) => i.feo_category_id).filter((id: any) => id != null),
    )
    const lockedDiffFromHeader = !isAdv && wishFeoSelected.value != null && meaningfulItems.some(
      (i: any) => i.from_plan && i.feo_category_id != null && i.feo_category_id !== wishFeoSelected.value,
    )
    const effectiveFeoPerItem = Boolean(
      wishForm.value.feo_per_item
      || lockedDiffFromHeader
      || (wishFeoSelected.value == null && distinctCats.size > 1),
    )
    if (effectiveFeoPerItem && !wishForm.value.feo_per_item) {
      wishForm.value.feo_per_item = true
    }

    let feo = wishFeoSelected.value
    if (!effectiveFeoPerItem && feo == null && distinctCats.size === 1) {
      feo = distinctCats.values().next().value as number
      wishFeoSelected.value = feo
    }
    const headerFeoForPayload = effectiveFeoPerItem
      ? (distinctCats.size === 1 ? (distinctCats.values().next().value as number) : null)
      : feo

    let title = (wishForm.value.title || '').trim().slice(0, 255)
    if (!title) {
      const names = wishForm.value.items.map(i => i.item_name).filter(Boolean)
      title = names.join(', ') || 'Новая заявка'
      if (title.length > 255) {
        title = names.length > 1
          ? `${names[0].slice(0, 120)} + ещё ${names.length - 1} поз.`
          : names[0].slice(0, 252) + '…'
      }
    }
    return {
      ...wishForm.value,
      feo_category_id: headerFeoForPayload,
      feo_per_item: effectiveFeoPerItem,
      title,
      contractor_id: wishForm.value.contractor_id || null,
      contractor_name: (wishForm.value.contractor_name || '').toString().trim() || null,
      execution_deadline: wishForm.value.execution_deadline || null,
      items: meaningfulItems
        .map(({ _selectedProduct, _photo_url, _description, _description_44fz, _price_meta, price_from_catalog, ...rest }) => {
          const plannedRow = (rest as any).feo_planned_item_id != null
            ? wishPlannedResiduals.value?.find(p => p.kind === 'planned_item' && p.id === (rest as any).feo_planned_item_id)
            : null
          const plannedCatId = plannedRow?.category_id ?? null
          const itemCatId = (rest as any).feo_category_id ?? plannedCatId
          const fromPlan = !!((rest as any).from_plan)
          const keepOnCatChange = shouldKeepPlannedItemOnCategoryChange(rest as any)
          const targetItemCatId = effectiveFeoPerItem
            ? (itemCatId ?? feo ?? null)
            : (fromPlan ? (itemCatId ?? feo ?? null) : (feo ?? null))
          const catMatchesPlanned = plannedRow != null && targetItemCatId != null && (
            plannedRow.category_id === targetItemCatId
            || (plannedRow.ancestor_ids || []).includes(targetItemCatId)
          )
          const keepPlannedItemId = (
            !isAdv
            && !keepOnCatChange
            && (rest as any).feo_planned_item_id != null
            && (plannedRow != null ? !catMatchesPlanned : (wishPlannedResiduals.value?.length ?? 0) > 0)
          )
            ? null
            : ((rest as any).feo_planned_item_id ?? null)

          return {
            ...rest,
            quantity: numOrNull((rest as any).quantity),
            unit_price: numOrNull((rest as any).unit_price),
            total_price: numOrNull((rest as any).total_price),
            feo_category_id: targetItemCatId,
            feo_planned_item_id: keepPlannedItemId,
            over_plan: keepPlannedItemId != null ? !!((rest as any).over_plan) : false,
          }
        }),
    }
  }
  function wishPayloadSnapshotJson(): string {
    try { return JSON.stringify(buildWishPayload()) } catch { return '' }
  }

  async function saveWish(andSubmit = false): Promise<boolean> {
    if (andSubmit) {
      const { valid } = await wishFormRef.value?.validate() ?? { valid: true }
      if (!valid) { await nextTick(); showValidationArrows(); return false }
      if (wishFeoCategoryMissing.value) {
        const message = wishForm.value.feo_per_item
          ? `Нельзя отправить на согласование: не выбрана конечная категория ФЭО у позиций (${wishItemsMissingFeoCategory.value.map((it: any) => it.item_name || 'без названия').join(', ')}). Выберите категорию в таблице позиций, углубившись до конечного уровня, либо «Не определена», если категория неизвестна.`
          : 'Нельзя отправить на согласование: не выбрана конечная категория ФЭО заявки. Выберите категорию в блоке выше, углубившись до конечного уровня, либо «Не определена», если категория неизвестна.'
        showSnack(message, 'error')
        await nextTick()
        highlightMissingFeoCategory()
        return false
      }
      if (wishFeoBranchHasPlannedItems.value) {
        const wishLabel = (editingWishId.value ? `Заявка №${editingWishId.value}` : 'Новая заявка')
          + (wishForm.value.title ? ` «${wishForm.value.title}»` : '')
        const unfilledItems = (wishForm.value.items as any[])
          .map((it: any, idx: number) => ({ it, idx }))
          .filter(({ it }) => (
            ((it.item_name || '').toString().trim() || Number(it.total_price) || Number(it.quantity))
            && it.feo_planned_item_id == null
          ))
        if (unfilledItems.length > 0) {
          const names = unfilledItems.slice(0, 5)
            .map(({ it, idx }) => `№${idx + 1} «${it.item_name || 'без названия'}»`)
            .join(', ')
          const more = unfilledItems.length > 5 ? `, …и ещё ${unfilledItems.length - 5}` : ''
          showSnack(`${wishLabel}: позиции без плановой позиции плана закупок — ${names}${more}. Выберите её или создайте новую кнопкой «Создать в плане закупок» — без выбора позиция увеличит плановую сумму категории.`, 'warning')
        }
      }
    }

    saving.value = true
    try {
      const payload = buildWishPayload()

      if (editingWishId.value) {
        const currentStatus = (wishForm.value as any).status || 'draft'
        const putResp = await apiFetch<any>(`/wishes/${editingWishId.value}`, { method: 'PUT', body: JSON.stringify(payload) })
        const newStatus = putResp?.status || currentStatus
        wishFormSavedSnapshot.value = JSON.stringify(payload)
        // заявка №115, 06.10: без переоткрытия карточки баннер превышения плана
        // не обновлялся после правки цены и сохранения — editingWish не брал
        // tz_over_plan_warnings из ответа PUT.
        if (editingWish.value && editingWish.value.id === editingWishId.value) {
          editingWish.value = { ...editingWish.value, tz_over_plan_warnings: putResp?.tz_over_plan_warnings ?? [] }
        }
        if (andSubmit && ['draft', 'rejected'].includes(currentStatus)) {
          const approversOutcome = await ensureApprovers(editingWishId.value)
          if (!approversOutcome.ok) {
            // 'error' — showSnack с текстом бэка уже показан внутри ensureApprovers
            // (например «верхним может быть только сотрудник с правом…»); здесь
            // не дублируем сообщение, только не отправляем.
            if (approversOutcome.reason === 'no-top') {
              showSnack('Не выбраны согласующие. Выберите «Верхнего согласующего» в разделе «Согласующие» — он станет согласующим.', 'error')
            }
            await nextTick()
            highlightMissingApprovers()
            return false
          }
          await apiFetch(`/wishes/${editingWishId.value}/submit`, { method: 'POST' })
          showSnack('Заявка отправлена на согласование')
        } else if (['approved', 'converted'].includes(currentStatus) && newStatus === 'submitted') {
          showSnack('Заявка изменена по существу и ушла на повторное согласование', 'error')
        } else if (['approved', 'converted'].includes(currentStatus)) {
          showSnack('Заявка обновлена, согласование сохранено')
        } else {
          showSnack('Заявка обновлена')
        }
      } else {
        const created = await apiFetch<any>('/wishes/', { method: 'POST', body: JSON.stringify(payload) })
        wishFormSavedSnapshot.value = JSON.stringify(payload)
        if (andSubmit && created?.id) {
          editingWishId.value = created.id
          const approversOutcome = await ensureApprovers(created.id)
          if (!approversOutcome.ok) {
            if (approversOutcome.reason === 'no-top') {
              showSnack('Черновик сохранён. Не выбраны согласующие. Выберите «Верхнего согласующего» в разделе «Согласующие» — он станет согласующим.', 'error')
            } else {
              showSnack('Черновик сохранён.', 'warning')
            }
            await reloadStagedMembers()
            await reloadApprovers()
            await reloadActiveTab()
            await nextTick()
            highlightMissingApprovers()
            return false
          }
          await apiFetch(`/wishes/${created.id}/submit`, { method: 'POST' })
          showSnack('Заявка отправлена на согласование')
        } else if (created?.id) {
          // Прикрепляем участников, выбранных до сохранения (совместное создание).
          const staged = getStagedMemberUserIds()
          for (const uid of staged) {
            try {
              await apiFetch(`/wishes/${created.id}/members`, {
                method: 'POST', body: JSON.stringify({ user_id: uid, role: 'participant' }),
              })
            } catch { /* дубликат/нет прав — пропускаем, не роняем сохранение */ }
          }
          // Черновик создан → переходим в режим редактирования, НЕ закрывая диалог,
          // чтобы блок «Участники заявки» остался виден и заявку можно было
          // дорасшарить нескольким людям.
          editingWishId.value = created.id
          showSnack(staged.length
            ? 'Черновик сохранён, участники добавлены'
            : 'Черновик сохранён — добавьте участников для совместной работы')
          await reloadStagedMembers()
          // Баг (прод, заявка №96): без этого вызова кандидаты на «Верхнего
          // согласующего» (GET /wishes/{id}/approvers/candidates, зависят от
          // субсидии заявки) не подгружались до переоткрытия диалога —
          // loadWishApprovers() внутри сам зовёт loadTopApproverCandidates().
          await reloadApprovers()
          await reloadActiveTab()
          return true
        }
      }

      wishDialog.value = false
      await reloadActiveTab()
      return true
    } catch (e: any) {
      if (await handleMissingDatesError(e, editingWish.value)) {
        return false
      }
      const fields = e?.payload?.fields
      if (Array.isArray(fields) && fields.length) {
        serverFieldErrors.value = {}
        for (const f of fields) {
          serverFieldErrors.value[f.field] = e?.payload?.message?.includes('обязательно')
            ? 'Заполните это поле'
            : 'Проверьте значение'
        }
        await nextTick()
        showValidationArrows()
        document.querySelector('.v-overlay--active .v-input--error')
          ?.scrollIntoView({ behavior: 'smooth', block: 'center' })
      }
      // Гейт (владелец, лист 2 №4): PUT на approved/converted заявку упёрся в
      // _withdraw_wish_from_plan (409) — связанная закупка уже ушла дальше «Плана
      // закупок», откат состава запрещён. Голый snackbar заменяем понятным
      // диалогом (см. convertedEditGateDialog выше, рендерится в WishFormDialog.vue).
      if (e?.status === 409 && ['approved', 'converted'].includes(editingWish.value?.status || '')) {
        convertedEditGateReason.value = e?.payload?.message || e?.detail || null
        convertedEditGateDialog.value = true
        return false
      }
      const msg = e?.payload?.message || e?.message || 'неизвестная ошибка'
      showSnack(`Не удалось сохранить: ${msg}`, 'error')
      return false
    } finally {
      saving.value = false
    }
  }

  // T3: общий обработчик 409 missing_needed_dates — используется в approveWish/saveWish/submitWish.
  async function handleMissingDatesError(e: any, wish?: Wish | null) {
    const det = e?.payload?.details
    if (e?.status !== 409 || det?.error_code !== 'missing_needed_dates') return false
    const missingIds: number[] = det.missing_item_ids || []
    const missingNames: string[] = det.missing_item_names || []
    wishConvertError.value = {
      message: det.message || e.message,
      missingItemIds: missingIds,
      missingItemNames: missingNames,
    }
    if (!wishDialog.value && wish) {
      await openEditDialog(wish)
    }
    if (missingIds.length > 0) {
      if (wishDateMode.value !== 'per_item') wishDateMode.value = 'per_item'
      await nextTick()
      highlightMissingDateItems(missingIds, missingNames)
    } else {
      await nextTick()
      highlightCommonDateField()
    }
    return true
  }

  // Гейт ФЭО (владелец, 2026-08-11): общий обработчик 409 missing_feo_category.
  async function handleMissingFeoCategoryError(e: any, wish: Wish): Promise<boolean> {
    const det = e?.payload?.details
    if (e?.status !== 409 || det?.error_code !== 'missing_feo_category') return false
    showSnack(det.message || e.message || 'Не выбрана категория ФЭО', 'error')
    if (!wishDialog.value) {
      await openEditDialog(wish)
    }
    await nextTick()
    highlightMissingFeoCategory()
    return true
  }

  // Гейт выбора плановой позиции (владелец, 05.11.2026): финальное согласование /
  // перевод в План закупок блокируется 409 missing_planned_items, если хотя бы у одной
  // позиции не выбрана плановая позиция.
  async function handleMissingPlannedItemsError(e: any, wish: Wish): Promise<boolean> {
    const det = e?.payload?.details
    if (e?.status !== 409 || det?.error_code !== 'missing_planned_items') return false
    const missingIds: number[] = det.missing_item_ids || []
    const missingNames: string[] = det.missing_item_names || []
    showSnack(det.message || e.message || 'Выберите плановые позиции перед согласованием', 'error')
    if (!wishDialog.value) {
      await openEditDialog(wish)
    }
    await nextTick()
    highlightMissingPlannedItems(missingIds, missingNames)
    return true
  }

  function highlightMissingPlannedItems(missingItemIds: number[] = [], missingItemNames: string[] = []) {
    const items = ((wishForm.value as any).items || []) as any[]
    let missingIndexes = new Set(
      items.map((it: any, idx: number) => (it?.id && missingItemIds.includes(it.id)) ? idx : -1).filter((i: number) => i !== -1)
    )
    if (!missingIndexes.size && missingItemNames.length) {
      const namesNorm = new Set(missingItemNames.map(n => String(n).trim().toLowerCase()).filter(Boolean))
      missingIndexes = new Set(
        items
          .map((it: any, idx: number) => namesNorm.has(String(it?.item_name || '').trim().toLowerCase()) ? idx : -1)
          .filter((i: number) => i !== -1)
      )
    }
    if (!missingIndexes.size) {
      missingIndexes = new Set(
        items
          .map((it: any, idx: number) => {
            const nonEmpty = (it?.item_name || '').toString().trim() || Number(it?.total_price) || Number(it?.quantity)
            return (nonEmpty && !it?.feo_planned_item_id) ? idx : -1
          })
          .filter((i: number) => i !== -1)
      )
    }

    // Владелец (замечание 3): при нехватке плановой позиции развернуть каждую строку,
    // чтобы поле плановой позиции присутствовало в DOM и стрелочка указывала на него.
    if (itemsEditorRef.value?.expandRows && missingIndexes.size > 0) {
      itemsEditorRef.value.expandRows(Array.from(missingIndexes))
    }

    const doHighlight = () => {
      const highlighted: HTMLElement[] = []
      missingIndexes.forEach(idx => {
        const item = items[idx]
        const uid = item?._uid ?? idx
        const target = (
          document.querySelector(`[data-field="item-feo-planned-select-${uid}"]`)
          || document.querySelector(`[data-field="item-feo-category-select-${uid}"]`)
          || document.getElementById(`item-row-${uid}`)
        ) as HTMLElement | null
        if (target) highlighted.push(target)
      })
      if (!highlighted.length) {
        highlightMissingFeoCategory()
        return
      }
      highlighted[0]?.scrollIntoView({ behavior: 'smooth', block: 'center' })
      highlighted.forEach(el => {
        el.classList.add('plan-bulk-row-pulse')
        setTimeout(() => el.classList.remove('plan-bulk-row-pulse'), 3000)
      })
      pointArrowsTo(highlighted)
    }

    if (itemsEditorRef.value?.expandRows && missingIndexes.size > 0) {
      window.setTimeout(doHighlight, 150)
    } else {
      doHighlight()
    }
  }

  // ── T3: highlight items without needed_date ──────────────────────────────
  function highlightMissingDateItems(missingItemIds: number[], missingItemNames: string[] = []) {
    if (!missingItemIds.length) return
    const dialogEl = document.querySelector('.v-dialog--active .v-card, .v-overlay--active .v-card') as HTMLElement | null
    if (!dialogEl) return

    const items = (wishForm.value as any).items as any[]
    let missingIndexes = new Set(
      items.map((it: any, idx: number) => missingItemIds.includes(it.id) ? idx : -1).filter((i: number) => i !== -1)
    )
    if (!missingIndexes.size && missingItemNames.length) {
      const namesNorm = new Set(missingItemNames.map(n => String(n).trim().toLowerCase()).filter(Boolean))
      missingIndexes = new Set(
        items
          .map((it: any, idx: number) => namesNorm.has(String(it.item_name || '').trim().toLowerCase()) ? idx : -1)
          .filter((i: number) => i !== -1)
      )
    }
    if (!missingIndexes.size) {
      missingIndexes = new Set(
        items
          .map((it: any, idx: number) => {
            const nonEmpty = (it.item_name || '').toString().trim() || Number(it.total_price) || Number(it.quantity)
            return (nonEmpty && !it.needed_date) ? idx : -1
          })
          .filter((i: number) => i !== -1)
      )
    }
    if (!missingIndexes.size) {
      highlightCommonDateField()
      return
    }

    const dateInputs = Array.from(dialogEl.querySelectorAll('td input[type="date"]')) as HTMLInputElement[]
    const highlighted: HTMLElement[] = []
    missingIndexes.forEach(idx => {
      const inp = dateInputs[idx]
      if (inp) highlighted.push(inp.closest('td') as HTMLElement || inp)
    })

    if (!highlighted.length) {
      highlightCommonDateField()
      return
    }

    highlighted[0]?.scrollIntoView({ behavior: 'smooth', block: 'center' })
    highlighted.forEach(el => {
      el.classList.add('wish-date-missing-pulse')
      setTimeout(() => el.classList.remove('wish-date-missing-pulse'), 3000)
    })
    pointArrowsTo(highlighted)
  }

  function highlightCommonDateField() {
    const dialogEl = document.querySelector('.v-dialog--active .v-card, .v-overlay--active .v-card') as HTMLElement | null
    if (!dialogEl) return
    const allDateInputs = Array.from(dialogEl.querySelectorAll('input[type="date"]')) as HTMLInputElement[]
    const commonInput = allDateInputs.find(inp => !inp.closest('td'))
    if (commonInput) {
      commonInput.scrollIntoView({ behavior: 'smooth', block: 'center' })
      const wrap = commonInput.closest('.v-field') as HTMLElement | null
      if (wrap) {
        wrap.classList.add('wish-date-missing-pulse')
        setTimeout(() => wrap.classList.remove('wish-date-missing-pulse'), 3000)
        pointArrowsTo([wrap])
      }
    }
  }

  // Superadmin: force-смена статуса.
  const WISH_FORCE_STATUS_OPTIONS = [
    { value: 'draft', title: 'Черновик' },
    { value: 'submitted', title: 'Отправлена' },
    { value: 'approved', title: 'Одобрена' },
    { value: 'waiting_funds', title: 'Лист ожидания' },
    { value: 'rejected', title: 'Отклонена' },
    { value: 'converted', title: 'Конвертирована' },
  ]
  const forceStatusValue = ref<string>('draft')
  const forcingStatus = ref(false)
  async function forceStatus(wishId?: number): Promise<boolean> {
    const targetId = wishId ?? editingWishId.value
    if (!targetId) { showSnack('Сначала откройте заявку', 'warning'); return false }
    const label = WISH_FORCE_STATUS_OPTIONS.find(o => o.value === forceStatusValue.value)?.title || forceStatusValue.value
    if (!confirm(`Принудительно установить статус «${label}»? Workflow-проверки будут пропущены.`)) return false
    forcingStatus.value = true
    try {
      await apiFetch(`/wishes/${targetId}/status`, {
        method: 'POST',
        body: JSON.stringify({ status: forceStatusValue.value }),
      })
      showSnack(`Статус принудительно изменён на «${label}»`)
      await reloadActiveTab()
      return true
    } catch (e: any) {
      showSnack(`Ошибка force-status: ${e?.detail || e?.payload?.message || e?.message || 'не удалось'}`, 'error')
      return false
    } finally {
      forcingStatus.value = false
    }
  }
  const rowForceStatusWish = ref<Wish | null>(null)
  function openRowForceStatus(wish: Wish) {
    forceStatusValue.value = wish.status || 'draft'
    rowForceStatusWish.value = wish
  }
  async function applyRowForceStatus() {
    if (!rowForceStatusWish.value) return
    if (await forceStatus(rowForceStatusWish.value.id)) rowForceStatusWish.value = null
  }

  return {
    // core state
    wishDialog, wishDialogLoading, editingWishId, editingWish, wishDateMode, wishConvertError,
    convertedEditGateDialog, convertedEditGateReason,
    applyCommonDateToAllItems, wishFormRef, wishSubmitBtnRef, itemsEditorRef,
    validationArrowsActive, validationArrowFrom, validationArrowTargets, dismissValidationArrows,
    pointArrowsTo, showValidationArrows,
    saving, serverFieldErrors, wishForm, selectedSubsidyName, selectedSubsidyOrgId, eventsForSubsidy,
    wishFeoSelected, wishFeoPerItemDisableDialog, wishFeoPerItemDisableCount,
    onWishFeoPerItemChange, cancelWishFeoPerItemDisable, confirmWishFeoPerItemDisable,
    orgMembers, loadOrgMembers, orgUsers, resolveUserPosition,
    staffMembers, loadStaffMembers, staffUsers,
    wishContractorInitial, onWishContractorSelect, onContractorNameInput,
    wishContractOptions, wishContractLoading, wishContractInitial, loadWishFrameworkContracts,
    wishFeoLeaves, wishFeoNodes, wishFeoTreeNodes, wishFeoTreeRawNodes, wishNodeAmounts,
    collectFeoDescendantIds, wishFeoBranchHasPlannedItems,
    wishPlannedResiduals, wishPlannedByCategory, reloadWishPlanned, onWishPlannedItemCreated,
    wishFeoStale, wishItemsMissingFeoCategory, wishFeoCategoryMissing, wishFeoCategoryMissingTooltip,
    wishFeoMissingTarget,
    wishItemsWithStaleFeoCategory, pickWishUnallocated, itemDiscrepancy, wishItemStatus,
    highlightMissingFeoCategory, highlightMissingApprovers, focusApproversField, onAddApproversClick,
    undoRedoWish, totalNmck, onSubsidyChange,
    isWishEditable, isDialogAssignee, isDialogCreator, canAssigneeAct, isChainApprover, setIsChainApprover,
    canEditWishFeo, canEditAssignee, canDecideWish, canWaiveTz, canManageWaitingFunds,
    resetForm, openCreateDialog, openEditDialog,
    wishFormSavedSnapshot, buildWishPayload, wishPayloadSnapshotJson, saveWish,
    handleMissingDatesError, handleMissingFeoCategoryError, handleMissingPlannedItemsError,
    highlightMissingDateItems, highlightCommonDateField, highlightMissingPlannedItems,
    WISH_FORCE_STATUS_OPTIONS, forceStatusValue, forcingStatus, forceStatus,
    rowForceStatusWish, openRowForceStatus, applyRowForceStatus,
  }
}

export type UseWishFormReturn = ReturnType<typeof useWishForm>
