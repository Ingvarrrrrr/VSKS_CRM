// useItemsBulkFeo — «ISSUE-3 PART B» bulk-assign FEO level to selected items
// (bulkFeoDialog + applyBulkFeo/applyBulkUnallocated) and the «Владелец
// 2026-08-06: общая кнопка "Создать в плане закупок"» flow (создать плановые
// позиции разом для всех непривязанных позиций, needPlanRows/runCreatePlannedBulk).
// Держатся в ОДНОМ файле (не разрезаны на useItemsBulkFeo.ts/useItemsPlanCreate.ts,
// как допускал план рефакторинга), потому что create-planned-bulk читает
// effectivePlannedItems, объявленный в bulk-assign-FEO блоке (нужен и там для
// bulk-диалога, и здесь — для needPlanRows.duplicateOf); дробить значило бы либо
// дублировать `props.plannedItems || []` в двух файлах под одним именем (ПРАВИЛО
// №6 — один источник), либо тащить его как проп из одного файла в другой, что не
// проще прямого вызова из одного места. Extracted from PurchaseItemsEditor.vue
// (monolith refactor, часть 3).
import { computed, reactive, ref, type Ref } from 'vue'
import { apiFetch } from '@/api'
import type { FeoNode } from '@/composables/useFeoLeaves'
import type { FeoPlanPosition, FeoPlanSelection } from '@/composables/useFeoPlannedResiduals'
import type { ToastType } from '@/composables/useToast'
import { isItemFeoCategoryLocked, isWishItemCategoryLockedByPlan, shouldKeepPlannedItemOnCategoryChange } from '@/utils/feoItemLock'

// EditorItem is structurally identical to the parent's; kept loose here (same
// convention as ItemsTableFlat.vue) since the parent owns the real shape.
type EditorItem = any

// «Если делаются разные категории ФЭО, то ... должна быть общая кнопка, которая
// "Создать в плане закупок" — при нажатии на неё все позиции, которые не привязались
// к плановым, надо создать будут в соответствующих категориях, как плановые, которые
// для них выбраны». Категория позиции — тот же эффективный узел, что используют
// per-item FeoPlannedItemsSelect в таблицах (item.feo_node_id ?? item.feo_category_id,
// см. ItemsTableFlat.vue/ItemsCardsView.vue/ItemsTableStages.vue).
export interface PlanCreateRow {
  idx: number
  uid: string | number
  name: string
  quantity: number | null
  unit: string
  amount: number | null
  categoryId: number
  categoryName: string
  // Дефект 2 (владелец, 2026-08-20): решение владельца — каждой строке своя ОТДЕЛЬНАЯ
  // плановая позиция, одноимённые НЕ объединяются (см. runCreatePlannedBulk). Это поле
  // чисто информационное — честно предупредить в предпросмотре, что в этой категории
  // уже есть плановая позиция с таким же именем, НЕ блокирует и НЕ меняет создание.
  duplicateOf: { id: number; name: string } | null
  // Жалоба владельца (29.09, п.3): нет колонки «Тип» в этом диалоге — тип
  // предзаполняется из каталога товара позиции, иначе из собственного типа
  // позиции закупки/заявки, иначе пусто (см. defaultItemTypeFor ниже). Строка
  // без типа блокирует кнопку «Создать» целиком (см. missingTypeRows/
  // createPlannedBulkDisabled) — то же требование, что и в диалоге «Новая
  // плановая позиция» (useFeoPlannedCreate.ts), только per-row.
  itemType: string | null
  productId: number | null
}

export interface UseItemsBulkFeoDeps {
  props: {
    plannedItems?: FeoPlanPosition[]
    subsidyId?: number | null
    feoPerItem?: boolean
    defaultFeoCategoryId?: number | null
    itemShape: 'purchase' | 'wish'
    isWishStage?: boolean
    // Корректировка утверждённой субсидии через проверку (02.10.2026, backend
    // app/routers/feo_planned_items.py::create_planned_item) — контекст
    // заявки/закупки, из формы которой жмут «Создать в плане закупок»
    // (runCreatePlannedBulk ниже). PurchaseItemsEditor.vue уже объявляет все
    // три поля как реальные пропсы (purchaseId/purchaseWishId — закупка и
    // заявка, её породившая; wishId — ещё не сохранённая заявка в itemShape
    // 'wish') и передаёт сюда ВЕСЬ `props` целиком, второй источник не заводим.
    purchaseId?: number | null
    purchaseWishId?: number | null
    wishId?: number | null
  }
  localItems: Ref<EditorItem[]>
  selectedItemIdxs: Ref<number[]>
  feoNodes: Ref<FeoNode[]>
  injectUnallocatedNode: (cat: { id: number; name: string; parent_id?: number | null }) => void
  emitUpdate: () => void
  emit: { (event: 'planned-item-created'): void }
  showSnack: (text: string, color?: ToastType, opts?: { actionText?: string; onAction?: () => void; duration?: number }) => void
  /** Каталог товаров (useItemsCatalog.ts::productById) — источник item_kind по
   *  product_id позиции (жалоба владельца, 29.09, п.3: предзаполнение типа
   *  «Тип из каталога, иначе тип позиции, иначе пусто»). ПРАВИЛО №6 — второй
   *  лукап каталога не заводим, читаем ту же карту, что и остальные места
   *  (itemCategoryOf/itemTypeOf в useItemsCatalog.ts). */
  productById?: Ref<Map<number, any>>
}

export function useItemsBulkFeo(deps: UseItemsBulkFeoDeps) {
  const { props, localItems, selectedItemIdxs, feoNodes, injectUnallocatedNode, emitUpdate, emit, showSnack, productById } = deps

  // ── ISSUE-3 PART B: bulk-assign FEO level to selected items ─────────────────
  const bulkFeoDialog = ref(false)
  const bulkFeoId = ref<number | null>(null)
  // F-PLAN: массово назначаемая плановая позиция (единый источник plan-positions) для bulk-диалога.
  const bulkPlannedSelection = ref<FeoPlanSelection | null>(null)
  const unallocatedLoading = ref(false)

  // F-PLAN: список плановых позиций для bulk-диалога — то же, что приходит в проп.
  const effectivePlannedItems = computed(() => props.plannedItems || [])

  // Предзаполнение диалога «Создать в плане закупок» для bulk-выбора — имя первой
  // выбранной позиции, сумма — Σ total_price ВСЕХ выбранных (агрегат по группе, не
  // одна позиция, как в построчных редакторах).
  const bulkPlannedPrefill = computed(() => {
    const rows = selectedItemIdxs.value.map(idx => localItems.value[idx]).filter((r): r is EditorItem => !!r)
    const first = rows.find(r => (r.item_name || '').trim())
    const amount = rows.reduce((sum, r) => sum + (Number(r.total_price) || 0), 0)
    return { name: first?.item_name ?? null, quantity: first?.quantity ?? null, unit: first?.unit ?? null, amount }
  })

  function _setBulkFeoDialog(open: boolean) {
    bulkFeoId.value = null
    bulkPlannedSelection.value = null
    bulkFeoDialog.value = open
  }
  const openBulkFeoDialog = () => _setBulkFeoDialog(true)
  const closeBulkFeoDialog = () => _setBulkFeoDialog(false)

  function _canBulkEditItemFeo(item: EditorItem): boolean {
    return !!item && !isItemFeoCategoryLocked(item) && !isWishItemCategoryLockedByPlan(item, !!props.isWishStage)
  }

  function _clearStalePlannedOnCategoryChange(item: EditorItem, targetCategoryId: number | null) {
    if (item.feo_planned_item_id == null || shouldKeepPlannedItemOnCategoryChange(item)) return
    const plannedCategoryId = effectivePlannedItems.value
      .find(p => p.kind === 'planned_item' && p.id === item.feo_planned_item_id)?.category_id
    if (plannedCategoryId !== targetCategoryId) {
      item.feo_planned_item_id = null
      item.over_plan = false
    }
  }

  function _finishBulkFeoApply() {
    closeBulkFeoDialog()
    selectedItemIdxs.value = []
    emitUpdate()
  }

  function applyBulkFeo() {
    if (bulkFeoId.value == null) return
    // Same rule as onItemFeoChange: feo_node_id всегда получает выбранный узел
    // (лист или промежуточная папка), feo_category_id — только когда узел лист.
    // Раньше здесь писался только feo_category_id, и поле позиции (которое
    // читает feo_node_id ?? feo_category_id) продолжало показывать старый путь.
    const isLeaf = feoNodes.value.find(n => n.id === bulkFeoId.value)?.is_leaf ?? false
    const planned = bulkPlannedSelection.value
    for (const idx of selectedItemIdxs.value) {
      const item = localItems.value[idx]
      if (!_canBulkEditItemFeo(item)) continue
      const newCategoryId = isLeaf ? bulkFeoId.value : null
      item.feo_node_id = bulkFeoId.value
      item.feo_category_id = newCategoryId
      // F-PLAN: массовое назначение плановой позиции — только когда выбрана явно в диалоге.
      if (planned) {
        if (planned.kind === 'planned_item') {
          item.feo_planned_item_id = planned.id
          // Дефект 1 (владелец, 2026-09-16): поиск по всей субсидии в
          // FeoPlannedItemsSelect позволяет выбрать плановую позицию ВНЕ дерева,
          // выбранного выше в этом же диалоге (bulkFeoId) — категория позиции
          // обязана последовать за плановой (тот же приём, что и в
          // useItemsFeo.ts::onItemPlannedChange), иначе сохранение расходится
          // с check_planned_item_category_link на бэке.
          const plannedCategoryId = effectivePlannedItems.value
            .find(p => p.kind === 'planned_item' && p.id === planned.id)?.category_id
          if (plannedCategoryId != null) {
            item.feo_node_id = plannedCategoryId
            item.feo_category_id = plannedCategoryId
          }
        } else {
          item.feo_planned_item_id = null
          item.feo_category_id = planned.id
          item.feo_node_id = planned.id
        }
        item.over_plan = false
      } else {
        _clearStalePlannedOnCategoryChange(item, newCategoryId)
      }
    }
    _finishBulkFeoApply()
  }

  async function applyBulkUnallocated(parentId: number | null) {
    if (!props.subsidyId) return
    unallocatedLoading.value = true
    try {
      const body: Record<string, unknown> = { subsidy_id: props.subsidyId }
      if (parentId != null) body.parent_id = parentId
      const cat = await apiFetch<{ id: number; name: string; parent_id: number | null }>('/feo-categories/unallocated', {
        method: 'POST',
        body: JSON.stringify(body),
      })
      // Добавить в feoNodes если отсутствует, пометив родителя не-листом.
      injectUnallocatedNode(cat)
      for (const idx of selectedItemIdxs.value) {
        const item = localItems.value[idx]
        if (!_canBulkEditItemFeo(item)) continue
        _clearStalePlannedOnCategoryChange(item, cat.id)
        item.feo_node_id = cat.id
        item.feo_category_id = cat.id
      }
      _finishBulkFeoApply()
    } catch (e: any) {
      showSnack(e?.payload?.message || e?.message || 'Ошибка получения категории «Не определена»', 'error')
    } finally {
      unallocatedLoading.value = false
    }
  }

  // ── Владелец 2026-08-06: общая кнопка «Создать в плане закупок» ─────────────
  // Этап 1 (владелец, 2026-09-02): «сейчас на закупке без per-item категорий
  // кнопка "Создать в плане закупок" гаснет, и расхождение нечем исправить» —
  // когда режим «разные категории ФЭО для каждого товара» (feoPerItem) ВЫКЛЮЧЕН,
  // эффективная категория позиции обязана быть категорией шапки (defaultFeoCategoryId),
  // а не собственным feo_category_id позиции (в этом режиме позиции вообще не
  // должны иметь свою категорию — см. backend _item_feo_mismatch reason="header",
  // который как раз и алярмит расхождение, если она вдруг есть). Когда feoPerItem
  // ВКЛЮЧЁН — прежнее поведение (своя категория позиции).
  function _effectiveFeoCategoryId(it: EditorItem): number | null {
    if (!props.feoPerItem) return props.defaultFeoCategoryId ?? null
    return it.feo_node_id ?? it.feo_category_id ?? null
  }

  // Кандидаты — непустое наименование, ещё нет привязки к плановой позиции (Ур.5).
  const _unlinkedCandidates = computed(() =>
    localItems.value
      .map((it, idx) => ({ it, idx }))
      .filter(({ it }) => (it.item_name || '').trim() && it.feo_planned_item_id == null)
  )

  // Владелец 2026-08-18: «У меня в закупке имеются позиции, не привязанные к
  // плановым. Это косяк, об этом надо сообщать!» — те же строки, что и
  // _unlinkedCandidates (непустое имя, feo_planned_item_id == null), НО без
  // over_plan=true: такие позиции сознательно заведены сверх плана (согласуется
  // отдельно, см. EditorItem.over_plan / F-PLAN2) и привязки к плановой позиции
  // не требуют — не считаем их «косяком». Гейт по subsidyId: без субсидии у
  // закупки нет плана вовсе, предупреждение всегда было бы включено — бесполезный шум.
  const itemsMissingPlan = computed(() => {
    if (props.itemShape !== 'purchase' || !props.subsidyId) return []
    return _unlinkedCandidates.value.filter(({ it }) => !it.over_plan).map(({ it }) => it)
  })

  const _pluralRu = (n: number, [one, few, many]: [string, string, string]): string =>
    n % 10 === 1 && n % 100 !== 11 ? one : n % 10 >= 2 && n % 10 <= 4 && (n % 100 < 12 || n % 100 > 14) ? few : many

  const itemsMissingPlanWord = computed(() => _pluralRu(itemsMissingPlan.value.length, ['позиция', 'позиции', 'позиций']))

  const itemsMissingPlanSummary = computed(() => {
    const names = itemsMissingPlan.value.map(it => (it.item_name || '').trim() || '—')
    const shown = names.slice(0, 3)
    const restCount = names.length - shown.length
    return shown.join(', ') + (restCount > 0 ? ` и ещё ${restCount}` : '')
  })

  // Тип по умолчанию для строки диалога «Создать в плане закупок (N)» (владелец,
  // 29.09, п.3) — каталог товара (product.item_kind, если у товара он реально
  // задан — Product.item_kind в БД по умолчанию "товар" на КАЖДОЙ записи, но это
  // Python-side default колонки, не «пользователь выбрал», поэтому ненадёжен как
  // сигнал; переносим только когда явно не совпадает с дефолтом ИЛИ когда своего
  // типа у позиции нет вовсе), иначе собственный item_type позиции закупки/заявки
  // (тот же v-select, что в ItemsTableFlat.vue), иначе пусто — человек выбирает
  // сам. НЕ дублирует apply_item_type_to_product/normalize_item_type (бэкенд,
  // ПРАВИЛО №6) — здесь только предзаполнение поля на фронте до отправки.
  function defaultItemTypeFor(it: EditorItem): string | null {
    const product = it.product_id != null ? productById?.value?.get(it.product_id) : undefined
    if (product?.item_kind) return product.item_kind
    return it.item_type || null
  }

  // Ручной выбор/правка типа по строке (per-row select + «Всем: …» сверху) —
  // хранится по idx позиции ПОВЕРХ дефолта из defaultItemTypeFor, переживает
  // пересчёт needPlanRows (тот — computed, пересоздаёт объекты строк при каждом
  // изменении localItems).
  const rowItemTypeOverrides = reactive<Record<number, string | null>>({})
  const setRowItemType = (idx: number, value: string | null) => { rowItemTypeOverrides[idx] = value }
  const setAllItemType = (value: string | null) => { for (const { idx } of _unlinkedCandidates.value) rowItemTypeOverrides[idx] = value }

  const needPlanRows = computed((): PlanCreateRow[] =>
    _unlinkedCandidates.value
      .map(({ it, idx }) => {
        const categoryId = _effectiveFeoCategoryId(it)
        if (categoryId == null) return null
        const categoryName = feoNodes.value.find(n => n.id === categoryId)?.name ?? `#${categoryId}`
        const name = (it.item_name || '').trim()
        // Дефект 2 (владелец, 2026-08-20): ЧЕСТНОЕ предупреждение — в этой категории уже
        // есть плановая позиция с таким же именем. Информационное, НЕ дедуп: runCreatePlannedBulk
        // ниже больше не привязывает к ней и не пропускает создание — каждая строка получает
        // свою отдельную плановую позицию (allow_duplicate_name), одноимённые не объединяются.
        const dup = (effectivePlannedItems.value || []).find(p =>
          p.kind === 'planned_item' && p.category_id === categoryId && _normalizePlanName(p.name) === _normalizePlanName(name)
        )
        const itemType = idx in rowItemTypeOverrides ? rowItemTypeOverrides[idx] : defaultItemTypeFor(it)
        return {
          idx, uid: it._uid ?? idx, name, quantity: it.quantity ?? null, unit: it.unit || '',
          amount: it.total_price ?? null, categoryId, categoryName,
          duplicateOf: dup ? { id: dup.id, name: dup.name } : null, itemType, productId: it.product_id ?? null,
        } as PlanCreateRow
      })
      .filter((r): r is PlanCreateRow => r != null)
  )

  const needPlanCount = computed(() => needPlanRows.value.length)

  // Жалоба владельца (29.09, п.3): кнопка «Создать» недоступна, пока у КАЖДОЙ
  // строки не выбран тип — missingTypeRows одновременно и гейт кнопки
  // (createPlannedBulkDisabled), и текст «Не указан тип: N · показать».
  const missingTypeRows = computed(() => needPlanRows.value.filter(r => !r.itemType))
  const createPlannedBulkDisabled = computed(() => needPlanRows.value.length === 0 || missingTypeRows.value.length > 0)

  const noCategoryCount = computed(() =>
    _unlinkedCandidates.value.filter(({ it }) => _effectiveFeoCategoryId(it) == null).length
  )

  // Дефект 2 (владелец, 2026-08-20): пункт 3 задачи — кнопка «Создать в плане закупок»
  // заблокирована, пока хоть у одной непривязанной позиции нет конечной категории ФЭО
  // (иначе клик по кнопке частично создаёт план и молча пропускает остальное — путаница).
  // Список нужен и для тултипа-объяснения, и для перехода/подсветки первой строки.
  const itemsMissingCategoryForPlan = computed(() =>
    _unlinkedCandidates.value
      .filter(({ it }) => _effectiveFeoCategoryId(it) == null)
      .map(({ it, idx }) => ({ idx, uid: it._uid ?? idx, name: (it.item_name || '').trim() || 'без названия' }))
  )

  const createPlannedBulkDialog = ref(false)
  const createPlannedBulkLoading = ref(false)
  const createPlannedBulkProgress = reactive({ done: 0, total: 0 })
  const createPlannedBulkFailures = ref<string[]>([])

  function openCreatePlannedBulkDialog() {
    createPlannedBulkFailures.value = []
    createPlannedBulkProgress.done = 0
    createPlannedBulkProgress.total = 0
    createPlannedBulkDialog.value = true
  }
  const closeCreatePlannedBulkDialog = () => { if (!createPlannedBulkLoading.value) createPlannedBulkDialog.value = false }

  function _pulseRowById(domId: string) {
    const el = document.getElementById(domId)
    if (!el) return
    el.scrollIntoView({ behavior: 'smooth', block: 'center' })
    el.classList.add('plan-bulk-row-pulse')
    setTimeout(() => el.classList.remove('plan-bulk-row-pulse'), 3000)
  }

  // Дефект 2, п.3 (владелец, 2026-08-20): клик по заблокированной кнопке «Создать в плане
  // закупок» не молчит — прокручивает к первой позиции без категории ФЭО и подсвечивает её
  // строку (тот же приём, что highlightMissingFeoCategory/highlightMissingDateItems в
  // WishesView.vue: pulse-класс + scrollIntoView, только здесь без общего arrow-оверлея —
  // компонент переиспользуется вне WishesView, ссылаться на её рефы нельзя). item-row-*
  // id проставлен на строку/карточку каждой позиции в ItemsTableFlat/ItemsCardsView/
  // ItemsTableStages (см. соответствующие файлы).
  function highlightMissingCategoryForPlan() {
    const first = itemsMissingCategoryForPlan.value[0]
    if (first) _pulseRowById(`item-row-${first.uid}`)
  }

  // Жалоба владельца (29.09, п.3): «Не указан тип: N · показать» рядом с
  // кнопкой «Создать» в CreatePlannedBulkDialog.vue — тот же приём подсветки,
  // что и highlightMissingCategoryForPlan выше, но id строк — внутри самого
  // диалога (`plan-bulk-type-row-*`, проставлен в CreatePlannedBulkDialog.vue),
  // а не на карточках/строках таблицы позиций под диалогом.
  function highlightMissingTypeRow() {
    const first = missingTypeRows.value[0]
    if (first) _pulseRowById(`plan-bulk-type-row-${first.uid}`)
  }

  // Дедуп — строго точное совпадение имени после нормализации (trim + схлопывание
  // пробелов + lower), НИКАКОГО fuzzy (правило проекта — fuzzy ложно сливал разные
  // SKU, см. Lessons: feedback_dedup_exact_only).
  function _normalizePlanName(s: string | null | undefined): string {
    return (s || '').trim().replace(/\s+/g, ' ').toLowerCase()
  }

  // Дефект 2 (владелец, 2026-08-20): решение владельца — «каждой строке своя отдельная
  // плановая позиция, одноимённые НЕ объединять». Раньше здесь был дедуп (внутри прогона
  // И против props.plannedItems) — 2 позиции заявки с одинаковым названием («Футболка
  // поло», 10 шт и 15 шт с разной печатью) схлопывались в одну плановую и роняли остаток
  // плана. Теперь КАЖДАЯ строка — отдельный POST с allow_duplicate_name:true (backend
  // feo_planned_items.py::create_planned_item, тот же флаг, что снимает интерактивный
  // 409 planned_item_duplicate_name у одиночного создания) — дедуп по имени внутри
  // категории сознательно пропускается, needPlanRows.duplicateOf выше только предупреждает
  // об этом в предпросмотре, не меняя поведение.
  async function runCreatePlannedBulk() {
    const rows = needPlanRows.value
    if (!rows.length) return
    // Жалоба владельца (29.09, п.3): защита от прямого вызова в обход
    // disabled-кнопки (см. createPlannedBulkDisabled) — не отправляем ни одного
    // запроса, пока хоть у одной строки нет типа.
    if (missingTypeRows.value.length > 0) return
    createPlannedBulkLoading.value = true
    createPlannedBulkFailures.value = []
    createPlannedBulkProgress.done = 0
    createPlannedBulkProgress.total = rows.length
    let anyChanged = false
    // Контекст заявки/закупки (владелец, корректировка утверждённой субсидии через
    // проверку, 02.10.2026) — обходит гейт assert_direct_edit на бэкенде, т.к. это
    // не прямая правка субсидии, а добор недостающего плана под заявку/закупку.
    // Для itemShape='purchase' своя закупка + заявка, её породившая; для 'wish' —
    // ещё не сохранённая заявка формы (см. докстринг полей в интерфейсе выше).
    const _ctxPurchaseId = props.itemShape === 'purchase' ? props.purchaseId : null
    const _ctxWishId = props.itemShape === 'purchase' ? props.purchaseWishId : props.wishId
    const _ctxQs = new URLSearchParams()
    if (_ctxPurchaseId) _ctxQs.set('purchase_id', String(_ctxPurchaseId))
    if (_ctxWishId) _ctxQs.set('wish_id', String(_ctxWishId))
    const _ctxUrl = '/feo-planned-items/' + (_ctxQs.toString() ? `?${_ctxQs.toString()}` : '')
    for (const row of rows) {
      const item = localItems.value[row.idx]
      if (!item) { createPlannedBulkProgress.done += 1; continue }
      try {
        const created = await apiFetch<{ id: number }>(_ctxUrl, {
          method: 'POST',
          body: JSON.stringify({
            feo_category_id: row.categoryId, name: row.name, quantity: row.quantity,
            unit: row.unit || null, amount: row.amount, allow_duplicate_name: true,
            // Тип (владелец, 29.09, п.3) — записывается и в плановую позицию
            // (FeoPlannedItem.item_type), и, «как в К5», в товар каталога, если
            // у него тип пуст (sync_product_kind=true → apply_item_type_to_product
            // на бэке, тот же путь, что и у диалога «Новая плановая позиция» —
            // ПРАВИЛО №6, второй механизм записи типа не заводим).
            item_type: row.itemType, product_id: row.productId, sync_product_kind: true,
          }),
        })
        item.feo_planned_item_id = created.id
        item.over_plan = false
        anyChanged = true
      } catch (e: any) {
        const status = e?.status
        const msg = e?.payload?.message || e?.message || 'неизвестная ошибка'
        createPlannedBulkFailures.value.push(`«${row.name}»${status ? ` (HTTP ${status})` : ''}: ${msg}`)
      } finally {
        createPlannedBulkProgress.done += 1
      }
    }
    if (anyChanged) { emitUpdate(); emit('planned-item-created') }
    createPlannedBulkLoading.value = false
    const failCount = createPlannedBulkFailures.value.length
    // Дефект 2, п.4 (владелец): ОДИН тост на весь прогон, не по одному на позицию.
    if (failCount === 0) {
      createPlannedBulkDialog.value = false
      showSnack(`Плановые позиции созданы: ${rows.length}`)
    } else {
      showSnack(`Готово ${rows.length - failCount} из ${rows.length}. Не удалось: ${createPlannedBulkFailures.value.join('; ')}`, 'error')
      // Диалог не закрываем — пусть видно, что не получилось; успевшие позиции уже привязаны.
    }
  }

  return {
    bulkFeoDialog, bulkFeoId, bulkPlannedSelection, unallocatedLoading,
    effectivePlannedItems, bulkPlannedPrefill,
    openBulkFeoDialog, closeBulkFeoDialog, applyBulkFeo, applyBulkUnallocated,
    itemsMissingPlan, itemsMissingPlanWord, itemsMissingPlanSummary,
    needPlanRows, needPlanCount, noCategoryCount, itemsMissingCategoryForPlan,
    createPlannedBulkDialog, createPlannedBulkLoading, createPlannedBulkProgress, createPlannedBulkFailures,
    openCreatePlannedBulkDialog, closeCreatePlannedBulkDialog,
    highlightMissingCategoryForPlan, runCreatePlannedBulk,
    // Жалоба владельца (29.09, п.3) — колонка «Тип» в CreatePlannedBulkDialog.vue.
    missingTypeRows, createPlannedBulkDisabled, setRowItemType, setAllItemType, highlightMissingTypeRow,
    // Экспортируется (владелец, 2026-09-16) для useItemsPlanSuggest.ts/
    // useFeoPlannedBulkMatch.ts — ПРАВИЛО №6, то же правило «feoPerItem выключен →
    // категория шапки, включён → своя категория позиции», что и выше в этом файле
    // (needPlanRows) и в ItemsTableFlat.vue::effectiveCategoryId — не копировать снова.
    effectiveFeoCategoryId: _effectiveFeoCategoryId,
  }
}
