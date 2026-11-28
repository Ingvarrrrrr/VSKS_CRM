// useItemsImport — Excel (2-step column mapping) + Smart (AI/QR) import, the
// product-match review dialog, the duplicate-merge dialog and the P1-B single
// product "repick" dialog for PurchaseItemsEditor. Extracted from
// PurchaseItemsEditor.vue (monolith refactor) — the presentational half
// (2-step wizard UI) already lives in components/items/ItemsImportWizard.vue;
// this composable owns all the state and business logic that drives it, so the
// parent stays a thin caller (props/emits/expose + composable wiring).
import { ref, computed, reactive, watch } from 'vue'
import { apiFetch, fetchWithNetworkRetry } from '@/api'
import type { ContractItem } from '@/types/contractItem'
import type { MatchCandidate } from '@/composables/useItemMatching'
import type { DupGroup, ResolvedGroup } from '@/components/DuplicateMergeDialog.vue'
import type { SumMismatchWarning, SumMismatchChoice } from '@/components/items/SumMismatchDialog.vue'
import { applySumMismatchChoice } from '@/utils/qtyPriceCheck'
import { uploadHttpErrorMessage } from '@/constants/uploadLimits'
import type { ToastType } from '@/composables/useToast'
import { tzTextsDiffer } from '@/utils/itemTz'
import type { TzCompareRow } from '@/components/items/ItemTzCompareDialog.vue'

// EditorItem is structurally identical to the parent's; kept loose here (same
// convention as ItemsTableFlat.vue/ItemsCardsView.vue) since the parent owns
// the real shape and this composable only reads/writes the fields it sets
// below.
type EditorItem = any

export interface ResolvedRow {
  query: string
  product_id: number | null
  create_new: boolean
  chosen_candidate?: MatchCandidate | null
}

export interface MatchRow {
  query: string
  status: 'auto' | 'suggest' | 'create'
  candidates: MatchCandidate[]
  _choice?: number | '__create__' | null
}

export interface UseItemsImportDeps {
  props: {
    purchaseId?: number | null
    defaultItemType?: string
    defaultUnit?: string
    defaultCountry?: string
    itemShape: 'purchase' | 'wish'
    defaultFeoPlannedItemId?: number | null
  }
  localItems: { value: EditorItem[] }
  localContractItems: { value: ContractItem[] }
  contractItemImportMode: { value: boolean }
  emitUpdate: () => void
  emitContractItemsUpdate: () => void
  emit: (event: 'reload-requested') => void
  showSnack: (text: string, color?: ToastType, opts?: { actionText?: string; onAction?: () => void; duration?: number }) => void
  nextUid: () => string
  // 2026-10-02 (.planning/quick/2026-10-02-vat-on-top): УПД-колонки «цена без
  // налога» (4) + «стоимость с налогом — всего» (9) — цена в импортируемых
  // строках БЕЗ НДС, сумма с НДС. Вызывается autoDetectMapping, когда она
  // распознала именно эту пару колонок — родитель (PurchaseItemsEditor.vue)
  // предлагает включить contract_vat_on_top (через showSnack action ниже),
  // сам флаг не трогает (одна точка правды — PurchaseVatBlock/form в
  // CreateOrderView.vue, Правило №6).
  suggestContractVatOnTop?: () => void
}

export function useItemsImport(deps: UseItemsImportDeps) {
  const {
    props, localItems, localContractItems, contractItemImportMode,
    emitUpdate, emitContractItemsUpdate, emit, showSnack, nextUid,
    suggestContractVatOnTop,
  } = deps

  // ── Excel import (legacy 2-step column mapping) ──────────────────────────────

  const itemsImportDialog = ref(false)
  const isSmartMode = ref(false)
  const itemsSourceMode = ref<'file' | 'url'>('file')
  const itemsSourceUrl = ref('')
  const itemsFileList = ref<File[] | File | null>(null)
  const itemsHeaderRow = ref<number | null>(null)
  const itemsDetectedHeaderRow = ref<number | null>(null)
  const itemsImportFile = ref<File | null>(null)
  const itemsImportLoading = ref(false)
  const itemsImportResult = ref<Record<string, any> | null>(null)
  const importStep = ref(1)
  const importPreviewData = ref<any>(null)
  const importSelectedSheet = ref('')
  const dragMapping = ref<Record<string, number | null>>({})
  const ignoredColumns = ref<number[]>([])
  const dragOverTarget = ref<string | null>(null)
  const importError = ref('')
  const smartImportFileList = ref<File[] | File | null>(null)
  const smartSheets = ref<any[]>([])
  const smartSelectedSheet = ref('')
  const smartHeaderRow = ref<number | null>(null)
  const smartDetectedHeaderRow = ref<number | null>(null)
  // Лимит 200 (владелец, 14.10.2026, план item-tz-description.md, п.4/Этап Б) —
  // ОДНА пара флагов для ЛЮБОГО пути импорта (xlsx/mapped/smart, nopid/pid);
  // backend отдаёт total_in_file/truncated — см. app/services/items_import_limits.py.
  const importTotalInFile = ref<number | null>(null)
  const importTruncated = ref(false)

  const TARGET_FIELDS = [
    { value: 'item_name',     title: 'Наименование позиции', required: true },
    { value: 'unit_price',    title: 'Цена за ед.',          required: false },
    { value: 'quantity',      title: 'Количество',           required: false },
    { value: 'unit',          title: 'Ед. изм.',             required: false },
    { value: 'total_price',   title: 'Сумма',                required: false },
    { value: 'description',   title: 'Описание',        required: false },
    { value: 'row_num',       title: '№',               required: false, hint: 'Номер строки в исходном документе' },
    { value: 'vat_rate',      title: 'Ставка НДС',      required: false },
    { value: 'vat_amount',    title: 'Сумма НДС',       required: false },
    { value: 'total_with_vat', title: 'Стоимость с НДС', required: false },
    { value: 'category',      title: 'Категория товара', required: false, hint: 'Для группировки/фильтрации; при конфликте главнее категория из каталога' },
    { value: 'product_type',  title: 'Вид товара',      required: false, hint: 'Вид внутри категории; при конфликте главнее вид из каталога' },
  ]

  const currentSheetData = computed(() => {
    if (!importPreviewData.value) return null
    const sheets = importPreviewData.value.sheets
    return sheets.find((s: any) => s.name === importSelectedSheet.value) || sheets[0]
  })

  const currentSheetHeaders = computed(() => currentSheetData.value?.headers || [])

  const mappingHasName = computed(() =>
    dragMapping.value['item_name'] !== null && dragMapping.value['item_name'] !== undefined
  )

  function isMapped(idx: number): boolean {
    return Object.values(dragMapping.value).includes(idx)
  }

  function isIgnored(idx: number): boolean {
    return ignoredColumns.value.includes(idx)
  }

  function isTargetFilled(field: string): boolean {
    return dragMapping.value[field] !== null && dragMapping.value[field] !== undefined
  }

  function getColumnLabel(idx: number): string {
    return (currentSheetHeaders.value[idx] as string) || `Столбец ${idx + 1}`
  }

  const unmappedCount = computed(() =>
    currentSheetHeaders.value.filter((_: any, i: number) => !isMapped(i) && !isIgnored(i)).length
  )

  function getSamples(idx: number): string[] {
    const sample = currentSheetData.value?.sample || []
    return (sample as any[][]).slice(0, 1)
      .map((row: any[]) => String(row[idx] ?? '').trim())
      .filter(Boolean)
  }

  function onDragStart(idx: number, e: DragEvent) {
    e.dataTransfer!.effectAllowed = 'move'
    e.dataTransfer!.setData('text/plain', String(idx))
  }

  function onDropToTarget(field: string, e: DragEvent) {
    const idx = parseInt(e.dataTransfer!.getData('text/plain'))
    for (const f of Object.keys(dragMapping.value)) {
      if (dragMapping.value[f] === idx) dragMapping.value[f] = null
    }
    dragMapping.value[field] = idx
    dragOverTarget.value = null
  }

  function onDropToUnresolved(e: DragEvent) {
    const idx = parseInt(e.dataTransfer!.getData('text/plain'))
    for (const f of Object.keys(dragMapping.value)) {
      if (dragMapping.value[f] === idx) dragMapping.value[f] = null
    }
    dragOverTarget.value = null
  }

  function unmapTarget(field: string) {
    dragMapping.value[field] = null
  }

  function ignoreColumn(idx: number) {
    for (const f of Object.keys(dragMapping.value)) {
      if (dragMapping.value[f] === idx) dragMapping.value[f] = null
    }
    if (!ignoredColumns.value.includes(idx)) ignoredColumns.value.push(idx)
  }

  /** УПД-колонки больше НЕ определяются здесь (Правило №6, задача
   * import-upd-detector 2026-10-02): единственный детектор раскладки УПД —
   * backend/app/services/items_import_parsing.py::build_upd_sheet_extra —
   * он находит строку кодов (А|1|1а|1б|2|2а|...), сам разбирает позиции и
   * отдаёт готовый auto_mapping в ответе /items/import-preview
   * (sheet.is_upd/sheet.auto_mapping/sheet.preview). applyServerAutoMapping
   * ниже просто ПРИМЕНЯЕТ этот маппинг — второй копии детектора тут нет. */
  function applyServerAutoMapping(autoMapping: Record<string, number>): Record<string, number | null> {
    const mapping: Record<string, number | null> = {}
    TARGET_FIELDS.forEach(f => { mapping[f.value] = null })
    for (const [field, idx] of Object.entries(autoMapping)) {
      if (field in mapping) mapping[field] = idx
    }
    // 2026-10-02: УПД-строка — цена (col 4) БЕЗ налога, total_price (col 9) —
    // С налогом → классический «НДС сверху» для стадии Договор. Предлагаем
    // включить переключатель, не трогая его молча (см. CreateOrderView.vue).
    suggestContractVatOnTop?.()
    return mapping
  }

  function autoDetectMapping(headers: string[]): Record<string, number | null> {
    const mapping: Record<string, number | null> = {}
    TARGET_FIELDS.forEach(f => { mapping[f.value] = null })

    // Keyword fallback (для документов, которые сервер не распознал как УПД).
    // Учитываем УПД headers ("Наименование товара (описание выполненных работ...)",
    // "Цена (тариф) за единицу", "Стоимость... с налогом - всего") + общие случаи.
    const used = new Set<number>()

    // First pass: total_price priority — "с налогом" over plain "стоимость"
    for (let i = 0; i < headers.length; i++) {
      const h = headers[i].toLowerCase()
      if (h.includes('с налогом') && (h.includes('всего') || h.includes('итог'))) {
        mapping.total_price = i; used.add(i); break
      }
    }

    const keywords: Record<string, string[]> = {
      item_name:      ['наименован', 'назван', 'описание выполн', 'описание оказ', 'товара', 'товар', 'предмет', 'name', 'продукц', 'описан', 'маршрут', 'направлени', 'рейс', 'билет', 'услуга', 'работа'],
      description:    ['характерист', 'тз', 'спецификац', 'specification'],
      quantity:       ['кол-во', 'количеств', 'объем', 'qty', 'кол.', 'кол '],
      unit_price:     ['цена (тариф)', 'цена', 'price', 'за единиц', 'за ед', 'тариф', 'стоимость', 'сумма билет', 'цена билет'],
      total_price:    ['всего', 'сумм', 'итого', 'total', 'стоимость'],
      unit:           ['ед. изм', 'единиц', 'ед.изм', 'изм', 'unit', 'ед.'],
      row_num:        ['№', 'n', 'no', '#', 'пп', 'п/п'],
      vat_rate:       ['ставка ндс', 'налоговая ставка', '% ндс', 'ндс %', 'vat rate'],
      vat_amount:     ['сумма ндс', 'налог', 'vat amount'],
      total_with_vat: ['с ндс', 'с учётом ндс', 'с налогом всего', 'итого с ндс', 'total with vat', 'к оплате', 'сумма с налогом'],
      category:       ['категор', 'category'],
      product_type:   ['вид товара'],
    }
    for (const [field, kws] of Object.entries(keywords)) {
      if (mapping[field] !== null) continue  // already set (e.g. total_price by с налогом)
      for (let i = 0; i < headers.length; i++) {
        if (used.has(i)) continue
        const h = headers[i].toLowerCase()
        if (kws.some(kw => h.includes(kw))) {
          mapping[field] = i; used.add(i); break
        }
      }
    }
    return mapping
  }

  watch(importSelectedSheet, (newSheet) => {
    if (!importPreviewData.value) return
    const sheet = importPreviewData.value.sheets?.find((s: any) => s.name === newSheet)
    if (sheet) {
      itemsDetectedHeaderRow.value = (sheet.header_row_offset ?? 0) + 1
      itemsHeaderRow.value = null
      dragMapping.value = sheet.is_upd && sheet.auto_mapping
        ? applyServerAutoMapping(sheet.auto_mapping)
        : autoDetectMapping(sheet.headers)
      ignoredColumns.value = []
    }
  })

  function openImportDialog() {
    isSmartMode.value = false
    itemsImportDialog.value = true
  }

  function openSmartImportDialog() {
    isSmartMode.value = true
    smartImportPreview.value = null
    smartImportResult.value = null
    smartImportFile.value = null
    smartImportFileList.value = []
    itemsSourceUrl.value = ''
    itemsSourceMode.value = 'file'
    itemsImportDialog.value = true
  }

  function switchImportMode(smart: boolean) {
    isSmartMode.value = smart
    // Reset state on mode switch
    itemsSourceMode.value = 'file'
    itemsSourceUrl.value = ''
    itemsFileList.value = null
    itemsHeaderRow.value = null
    itemsDetectedHeaderRow.value = null
    smartImportFile.value = null
    smartImportFileList.value = []
    smartSheets.value = []
    smartSelectedSheet.value = ''
    smartHeaderRow.value = null
    smartDetectedHeaderRow.value = null
    smartImportPreview.value = null
    smartImportColumns.value = null
    smartImportResult.value = null
    importStep.value = 1
    importPreviewData.value = null
    itemsImportFile.value = null
    importError.value = ''
    columnMappingApplied.value = false
  }

  function closeImportDialog() {
    itemsImportDialog.value = false
    importStep.value = 1
    itemsSourceMode.value = 'file'
    itemsSourceUrl.value = ''
    itemsFileList.value = null
    itemsHeaderRow.value = null
    itemsDetectedHeaderRow.value = null
    smartImportFile.value = null
    smartImportFileList.value = []
    smartSheets.value = []
    smartSelectedSheet.value = ''
    smartHeaderRow.value = null
    smartDetectedHeaderRow.value = null
    itemsImportFile.value = null
    importPreviewData.value = null
    dragMapping.value = {}
    ignoredColumns.value = []
    itemsImportResult.value = null
    importError.value = ''
    isSmartMode.value = false
  }

  async function doImportPreview(keepSheet = false) {
    if (itemsSourceMode.value === 'file' && !itemsImportFile.value) return
    if (itemsSourceMode.value === 'url' && !itemsSourceUrl.value) return
    itemsImportLoading.value = true
    try {
      const prevSheet = keepSheet ? importSelectedSheet.value : ''
      const fd = new FormData()
      if (itemsSourceMode.value === 'url' && itemsSourceUrl.value) {
        fd.append('source_url', itemsSourceUrl.value.trim())
      } else if (itemsImportFile.value) {
        fd.append('file', itemsImportFile.value)
      }
      if (prevSheet) fd.append('sheet_name', prevSheet)
      if (itemsHeaderRow.value != null && itemsHeaderRow.value >= 1) {
        fd.append('header_row', String(itemsHeaderRow.value))
      }
      // Чтение файла ничего не пишет в БД — безопасно для одного тихого
      // повтора при обрыве сети (Правило №6: тот же хелпер/сообщение, что у
      // apiFetch, владелец 29.09, см. api.ts).
      const resp = await fetchWithNetworkRetry(() => fetch('/api/purchases/items/import-preview', {
        method: 'POST',
        headers: {} as HeadersInit,
        body: fd,
      }), { retryable: true, suppressErrorDialog: true })
      if (!resp.ok) {
        const err = await resp.json().catch(() => ({}))
        throw new Error(err.detail || `Ошибка ${resp.status}`)
      }
      const data = await resp.json()
      importPreviewData.value = data
      const sheets = data.sheets || []
      const chosenSheetName = (prevSheet && sheets.some((s: any) => s.name === prevSheet))
        ? prevSheet
        : (sheets[0]?.name || '')
      importSelectedSheet.value = chosenSheetName
      const chosenSheet = sheets.find((s: any) => s.name === chosenSheetName) || sheets[0]
      itemsDetectedHeaderRow.value = chosenSheet ? ((chosenSheet.header_row_offset ?? 0) + 1) : null
      dragMapping.value = chosenSheet?.is_upd && chosenSheet?.auto_mapping
        ? applyServerAutoMapping(chosenSheet.auto_mapping)
        : autoDetectMapping(chosenSheet?.headers || [])
      ignoredColumns.value = []
      importStep.value = 2
    } catch (e: any) {
      // fetchWithNetworkRetry кладёт человекочитаемое сообщение сети в
      // e.payload.message — читаем его в приоритете, иначе e.message
      // показывал бы голый «Failed to fetch».
      showSnack(e?.payload?.message || e?.message || 'Ошибка чтения файла', 'error')
    } finally {
      itemsImportLoading.value = false
    }
  }

  function buildEditorItemFromRow(row: any[], mapping: Record<string, number | null>): EditorItem {
    function getVal(field: string): any {
      const idx = mapping[field]
      if (idx === null || idx === undefined) return null
      return row[idx] ?? null
    }
    const unitPrice = getVal('unit_price') !== null ? Number(getVal('unit_price')) : null
    const quantity = getVal('quantity') !== null ? Number(getVal('quantity')) : null
    const totalPrice = getVal('total_price') !== null
      ? Number(getVal('total_price'))
      : (unitPrice !== null && quantity !== null ? Math.round(unitPrice * quantity * 100) / 100 : null)

    const item: EditorItem = {
      product_id: null,
      item_name: String(getVal('item_name') ?? '').trim(),
      item_type: props.defaultItemType,
      quantity,
      unit: String(getVal('unit') ?? props.defaultUnit).trim() || props.defaultUnit,
      unit_price: unitPrice,
      total_price: totalPrice,
      country_origin: props.defaultCountry,
      _selectedProduct: null,
      _photo_url: undefined,
      _description: String(getVal('description') ?? '').trim() || undefined,
      _description_44fz: undefined,
    }
    if (props.itemShape === 'purchase') {
      item.final_unit_price = null
      item.final_total = null
      // F-PLAN: импортированные строки сразу наследуют шапочную плановую позицию
      item.feo_planned_item_id = props.defaultFeoPlannedItemId ?? null
    }
    return item
  }

  const _MAPPED_COL_PARAM_NAMES: Record<string, string> = {
    item_name:     'col_item_name',
    description:   'col_description',
    quantity:      'col_quantity',
    unit_price:    'col_unit_price',
    total_price:   'col_total_price',
    unit:          'col_unit',
    row_num:       'col_row_num',
    vat_rate:      'col_vat_rate',
    vat_amount:    'col_vat_amount',
    total_with_vat: 'col_total_with_vat',
    category:      'col_category',
    product_type:  'col_product_type',
  }

  /** Строит query-параметры col_* / header_row_offset / sheet_name из произвольного
   * маппинга поле→индекс столбца — общий билдер для ручного режима (dragMapping)
   * и smart-превью (autoDetectMapping/applyServerAutoMapping), чтобы не заводить
   * вторую копию paramMap (Правило №6). */
  function _buildMappedColParams(
    mapping: Record<string, number | null | undefined>,
    headerRowOffset: number,
    sheetName?: string,
  ): URLSearchParams {
    const params = new URLSearchParams()
    if (sheetName) params.set('sheet_name', sheetName)
    if (headerRowOffset > 0) params.set('header_row_offset', String(headerRowOffset))
    for (const [field, colIdx] of Object.entries(mapping)) {
      if (colIdx !== null && colIdx !== undefined && _MAPPED_COL_PARAM_NAMES[field]) {
        params.set(_MAPPED_COL_PARAM_NAMES[field], String(colIdx))
      }
    }
    return params
  }

  function _mappedColParams(): URLSearchParams {
    const headerRowOffset = currentSheetData.value?.header_row_offset ?? 0
    return _buildMappedColParams(dragMapping.value, headerRowOffset, importSelectedSheet.value)
  }

  /** POST /api/purchases/items/import-mapped-nopid — вызов, общий для ручного
   * маппинга (doMappedImport, wish/no-pid ветка) и для smart-превью DOCX/PDF/HTML
   * без purchaseId (doSmartPreview). Раньше smart-превью читал только sample
   * (5 строк) из import-preview и терял первую позицию лишним slice — реальные
   * ПОЛНЫЕ строки даёт только этот эндпоинт (Правило №6 — один механизм чтения
   * всех строк файла, не плодим второй сэмпл-парсер). */
  async function _fetchMappedImportNoPid(
    file: File | null,
    mapping: Record<string, number | null | undefined>,
    headerRowOffset: number,
    sheetName?: string,
  ): Promise<{ items: any[]; added: number; warnings: SumMismatchWarning[]; debug?: any; total_in_file?: number; truncated?: boolean }> {
    const params = _buildMappedColParams(mapping, headerRowOffset, sheetName)
    if (itemsHeaderRow.value != null && itemsHeaderRow.value >= 1) {
      params.set('header_row', String(itemsHeaderRow.value))
    }
    const fd = new FormData()
    if (itemsSourceMode.value === 'url' && itemsSourceUrl.value) {
      fd.append('source_url', itemsSourceUrl.value.trim())
      params.set('source_url', itemsSourceUrl.value.trim())
    } else if (file) {
      fd.append('file', file)
    }
    if (sheetName) fd.append('sheet_name', sheetName)
    if (itemsHeaderRow.value != null && itemsHeaderRow.value >= 1) {
      fd.append('header_row', String(itemsHeaderRow.value))
    }
    // Только чтение файла (ничего не пишет в БД на этапе заявки) — безопасно
    // для одного тихого повтора при обрыве сети (Правило №6, тот же хелпер/
    // сообщение, что у apiFetch, владелец 29.09, см. api.ts).
    const resp = await fetchWithNetworkRetry(() => fetch(`/api/purchases/items/import-mapped-nopid?${params}`, {
      method: 'POST',
      headers: {} as HeadersInit,
      body: fd,
    }), { retryable: true, suppressErrorDialog: true })
    if (!resp.ok) {
      const errText = await resp.text().catch(() => '')
      let detail = `Ошибка ${resp.status}`
      try { detail = JSON.parse(errText).detail || detail } catch { /* */ }
      throw new Error(detail)
    }
    return resp.json()
  }

  /** Один вызов /{pid}/items/import-mapped — confirm=false для предпросмотра
   * с warnings (Дефект 2), confirm=true (+resolutions) для реального импорта.
   *
   * Тот же дефект, что и HTTP 414 у импорта ФЭО (владелец, 2026-09-17,
   * см. useFeoImport.ts::doFeoMappedImport) — раньше col_* / confirm /
   * resolutions уходили в query-строку POST'а, здесь пока не выстрелило
   * только из-за меньшего масштаба (resolutions растёт по числу строк с
   * sum_mismatch, а не по числу категорий субсидии). Теперь всё уходит в
   * то же тело FormData, что и файл (backend принимает форму/query
   * одинаково — см. app/services/request_params.py). */
  async function _requestMappedImportPid(
    confirm: boolean,
    resolutions?: Record<number, SumMismatchChoice>,
    tzChoices?: Record<string, 'catalog' | 'file'>,
  ) {
    const fd = new FormData()
    if (itemsSourceMode.value === 'url' && itemsSourceUrl.value) {
      fd.append('source_url', itemsSourceUrl.value.trim())
    } else if (itemsImportFile.value) {
      fd.append('file', itemsImportFile.value as File)
    }
    if (importSelectedSheet.value) fd.append('sheet_name', importSelectedSheet.value)
    if (itemsHeaderRow.value != null && itemsHeaderRow.value >= 1) {
      fd.append('header_row', String(itemsHeaderRow.value))
    }
    const params = _mappedColParams()
    params.set('confirm', String(confirm))
    if (resolutions) params.set('resolutions', JSON.stringify(resolutions))
    if (tzChoices && Object.keys(tzChoices).length) params.set('tz_choices', JSON.stringify(tzChoices))
    for (const [k, v] of params.entries()) fd.append(k, v)
    // confirm=false — предпросмотр расхождений сумм, ничего не пишет,
    // безопасен для одного тихого повтора при обрыве сети; confirm=true —
    // настоящая запись, без повтора (Правило №6, тот же хелпер/сообщение,
    // что у apiFetch, владелец 29.09, см. api.ts).
    const resp = await fetchWithNetworkRetry(() => fetch(`/api/purchases/${props.purchaseId}/items/import-mapped`, {
      method: 'POST',
      headers: {} as HeadersInit,
      body: fd,
    }), { retryable: !confirm, suppressErrorDialog: true })
    if (!resp.ok) {
      const uploadMsg = uploadHttpErrorMessage(resp.status)
      if (uploadMsg) throw new Error(uploadMsg)
      const errText = await resp.text().catch(() => '')
      let detail = `Ошибка ${resp.status}`
      try { detail = JSON.parse(errText).detail || detail } catch { /* */ }
      throw new Error(detail)
    }
    return resp.json()
  }

  function _handleMappedImportPidResult(data: any) {
    itemsImportResult.value = data
    importStep.value = 3
    if (data.added > 0) {
      showSnack(`Импортировано ${data.added} позиций`)
      emit('reload-requested')
    } else {
      importError.value = 'Не удалось импортировать ни одной позиции. Проверьте маппинг столбцов.'
      if (data.debug) {
        const d = data.debug
        showSnack(
          `Импортировано 0 позиций. Обработано строк: ${d.rows_processed}. ` +
          `Пустое наименование: ${d.skipped_empty_name}. ` +
          `Отброшено как «итого/подпись»: ${d.skipped_junk_row}. ` +
          `Первые строки данных: ${JSON.stringify(d.first_3_rows_sample)}`,
          'warning'
        )
      }
    }
  }

  async function doMappedImport() {
    if (!itemsImportFile.value && !itemsSourceUrl.value) return
    itemsImportLoading.value = true
    itemsImportResult.value = null
    importError.value = ''
    try {
      if (props.purchaseId) {
        // Purchase context — двухфазно: confirm=false сначала (Дефект 2,
        // владелец 2026-09-14) — если файл без расхождений сумм, второй
        // вызов уходит сразу же (тот же UX в один клик, что и раньше).
        const preview = await _requestMappedImportPid(false)
        const warnings: SumMismatchWarning[] = preview.warnings || []
        // Окно сравнения ТЗ (план item-tz-description.md, Этап Б) — preview
        // уже отдаёт description (файл) и catalog_description (каталог)
        // раздельно (ПРАВИЛО №6, та же проверка tzTextsDiffer, что и у
        // остальных путей импорта); собираем выбор ДО confirm=true.
        const tzChoices = await resolveTzChoicesForPreviewRows(preview.preview || [])
        if (warnings.length > 0) {
          sumMismatchWarnings.value = warnings
          sumMismatchShow.value = true
          _pendingSumMismatchResolve = async (resolutions) => {
            itemsImportLoading.value = true
            try {
              const finalData = await _requestMappedImportPid(true, resolutions, tzChoices)
              _handleMappedImportPidResult(finalData)
            } catch (e: any) {
              importError.value = e?.message ?? 'Ошибка импорта'
              importStep.value = 3
              showSnack('Ошибка импорта', 'error')
            } finally {
              itemsImportLoading.value = false
            }
          }
          return
        }
        const finalData = await _requestMappedImportPid(true, undefined, tzChoices)
        _handleMappedImportPidResult(finalData)
      } else {
        // Wish / no-pid context — вызов backend import-mapped-nopid (общий
        // хелпер _fetchMappedImportNoPid — тот же, что использует smart-превью
        // DOCX/PDF/HTML ниже, Правило №6).
        const sheet = importPreviewData.value?.sheets?.find((s: any) => s.name === importSelectedSheet.value)
          ?? importPreviewData.value?.sheets?.[0]
        if (!sheet) { showSnack('Нет данных превью', 'error'); return }
        const headerRowOffsetNoPid = currentSheetData.value?.header_row_offset ?? 0
        const dataNoPid = await _fetchMappedImportNoPid(
          itemsImportFile.value, dragMapping.value, headerRowOffsetNoPid, importSelectedSheet.value
        )
        const backendItems: any[] = dataNoPid.items || []
        const warnings: SumMismatchWarning[] = dataNoPid.warnings || []
        importTotalInFile.value = dataNoPid.total_in_file ?? null
        importTruncated.value = !!dataNoPid.truncated
        // Владелец (2026-09-16): «для позиций из каталога должны подтягиваться
        // картинки» — backend (import-mapped-nopid) теперь сам сопоставляет
        // товар по точному имени и отдаёт product_id/photo_url/description/unit
        // от найденного товара; кладём их в строку тем же полем (_photo_url),
        // каким фото-колонка редактора уже пользуется при импорте в закупку.
        // Своё ТЗ (из файла) и каталожная подсказка — РАЗДЕЛЬНО (план
        // item-tz-description.md, Этап Б, владелец 14.10.2026): bi.description —
        // текст из файла (кандидат на own tz_description), bi.catalog_description —
        // описание сматченного товара каталога (hint). Окно сравнения
        // (maybeResolveTzCompare в commitNewItems ниже) решает окончательно.
        const buildNewItems = () => backendItems.map((bi) => ({
          _uid: nextUid(),
          _row: bi.row,
          product_id: bi.product_id ?? null,
          item_name: bi.item_name || '',
          item_type: bi.item_type || 'товар',
          quantity: bi.quantity ?? 1,
          unit: bi.unit || 'шт',
          unit_price: bi.unit_price ?? 0,
          total_price: bi.total_price ?? 0,
          country_origin: 'РФ',
          _photo_url: bi.photo_url ?? undefined,
          tz_description: (bi.description || '').toString().trim() || null,
          _description: bi.catalog_description || undefined,
          _category: bi.category || '',
          _product_type: bi.product_type || '',
        } as EditorItem))
        const commitNewItems = (newItems: EditorItem[]) => {
          maybeResolveTzCompare(newItems, (finalItems) => {
            localItems.value = [...localItems.value, ...finalItems]
            emitUpdate()
            itemsImportResult.value = { imported: finalItems.length, added: finalItems.length }
            importStep.value = 3
            showSnack(`Добавлено позиций: ${finalItems.length}`)
          })
        }
        if (warnings.length > 0) {
          sumMismatchWarnings.value = warnings
          sumMismatchShow.value = true
          _pendingSumMismatchResolve = (resolutions) => {
            const newItems = buildNewItems()
            for (const item of newItems) {
              applySumMismatchChoice(item, resolutions[item._row])
            }
            commitNewItems(newItems)
          }
          return
        }
        commitNewItems(buildNewItems())
      }
    } catch (e: any) {
      importError.value = e?.message ?? 'Ошибка импорта'
      importStep.value = 3
      showSnack('Ошибка импорта', 'error')
    } finally {
      itemsImportLoading.value = false
    }
  }

  async function doImportAllTables() {
    if (!importPreviewData.value?.sheets?.length) return
    if (!props.purchaseId) {
      showSnack('Множественный импорт доступен только для существующей закупки', 'warning')
      return
    }
    itemsImportLoading.value = true
    let totalAdded = 0
    let totalErrors: any[] = []
    try {
      for (const sheet of importPreviewData.value.sheets) {
        const detected = autoDetectMapping(sheet.headers)
        // Skip tables where we couldn't find item_name column
        if (detected['item_name'] === null || detected['item_name'] === undefined) {
          totalErrors.push({ sheet: sheet.name, reason: 'не найден столбец Наименование' })
          continue
        }
        const params = new URLSearchParams()
        if (sheet.name) params.set('sheet_name', sheet.name)
        params.set('header_row_offset', String(sheet.header_row_offset ?? 0))
        params.set('col_item_name', String(detected['item_name']))
        if (detected['quantity'] !== null) params.set('col_quantity', String(detected['quantity']))
        if (detected['unit_price'] !== null) params.set('col_unit_price', String(detected['unit_price']))
        if (detected['total_price'] !== null) params.set('col_total_price', String(detected['total_price']))
        if (detected['unit'] !== null) params.set('col_unit', String(detected['unit']))
        const fd = new FormData()
        fd.append('file', itemsImportFile.value as File)
        try {
          const resp = await fetch(`/api/purchases/${props.purchaseId}/items/import-mapped?${params.toString()}`, {
            method: 'POST',
            headers: {} as HeadersInit,
            body: fd,
          })
          if (!resp.ok) {
            const err = await resp.json().catch(() => ({}))
            totalErrors.push({ sheet: sheet.name, reason: err.detail || `HTTP ${resp.status}` })
            continue
          }
          const r = await resp.json()
          totalAdded += (r.added || 0)
        } catch (e: any) {
          totalErrors.push({ sheet: sheet.name, reason: e.message || 'network error' })
        }
      }
      if (totalAdded > 0) {
        showSnack(`Импортировано ${totalAdded} позиций из ${importPreviewData.value.sheets.length} таблиц${totalErrors.length ? ` (с ошибками в ${totalErrors.length})` : ''}`)
        emit('reload-requested')
        itemsImportDialog.value = false
      } else {
        const summary = totalErrors.length
          ? `Все таблицы пропущены. Причины: ${totalErrors.map(e => `${e.sheet}: ${e.reason}`).join('; ')}`
          : 'Ни одной позиции не импортировано'
        showSnack(summary, 'warning')
      }
    } finally {
      itemsImportLoading.value = false
    }
  }

  // ── Smart import ──────────────────────────────────────────────────────────────

  const smartImportFile = ref<File | null>(null)
  const smartImportLoading = ref(false)
  const smartImportSkipCatalog = ref(false)   // import-no-clutter: тогл «не добавлять в каталог»
  const smartImportPreview = ref<any[] | null>(null)
  const smartImportColumns = ref<string[] | null>(null)
  const smartImportResult = ref<{ added: number; matched_catalog: number; unmatched: number } | null>(null)

  // ── Product match review dialog ───────────────────────────────────────────────
  const matchReviewShow = ref(false)
  const matchReviewRows = ref<MatchRow[]>([])

  // ── Duplicate merge dialog (by product_id, after smart-import matching) ──────
  const dupMergeShow = ref(false)
  const dupMergeGroups = ref<DupGroup[]>([])
  // Pending items waiting for user decision in DuplicateMergeDialog
  let _pendingMergeItems: EditorItem[] = []

  // ── Sum-mismatch dialog (Дефект 2, владелец, 2026-09-14): кол-во × цена ≠
  // сумма из файла — показываем ПЕРЕД тем, как позиции попадут в localItems
  // (nopid-потоки) или будут реально сохранены (pid-потоки), и даём выбор
  // по каждой строке (recalc_sum/recalc_price/keep). Один диалог на все
  // пути импорта позиций (Правило №6 — не изобретаем второй UI для того же
  // выбора, что уже есть у DuplicateMergeDialog для дублей). ──
  const sumMismatchShow = ref(false)
  const sumMismatchWarnings = ref<SumMismatchWarning[]>([])
  // Что делать, когда пользователь применил свой выбор в диалоге — задаётся
  // тем вызовом, который показал диалог (nopid-mapped/pid-mapped/...).
  let _pendingSumMismatchResolve: ((resolutions: Record<number, SumMismatchChoice>) => void) | null = null

  function onSumMismatchConfirm(resolutions: Record<number, SumMismatchChoice>) {
    const cb = _pendingSumMismatchResolve
    _pendingSumMismatchResolve = null
    cb?.(resolutions)
  }

  // ── Своё ТЗ при импорте: окно сравнения с каталогом (план item-tz-description.md,
  // Этап Б, владелец 14.10.2026). Backend (Этап А) отдаёт description (текст из
  // файла) и catalog_description (описание сматченного товара) РАЗДЕЛЬНО —
  // maybeResolveTzCompare — ЕДИНАЯ точка, которая решает, нужно ли спросить
  // пользователя, ПЕРЕД тем как позиции попадут в localItems (ПРАВИЛО №6: один
  // механизм на все пути импорта, не три копии). Показывается, только если есть
  // хоть одна строка с различием (tzTextsDiffer, utils/itemTz.ts); по умолчанию
  // выбор "из файла" (владелец, п.3 плана). ──
  const tzCompareShow = ref(false)
  const tzCompareRows = ref<TzCompareRow[]>([])
  let _pendingTzCompareItems: EditorItem[] = []
  let _pendingTzCompareCommit: ((items: EditorItem[]) => void) | null = null

  function maybeResolveTzCompare(newItems: EditorItem[], commitFn: (items: EditorItem[]) => void) {
    const rows: TzCompareRow[] = []
    newItems.forEach((it, idx) => {
      const catalogText = (it._description || '').toString().trim()
      const fileText = (it.tz_description || '').toString().trim()
      if (catalogText && fileText && tzTextsDiffer(catalogText, fileText)) {
        rows.push({ idx, itemName: it.item_name || '', catalogText, fileText, choice: 'file' })
      }
    })
    if (!rows.length) { commitFn(newItems); return }
    _tzCompareMode = 'items'
    tzCompareRows.value = rows
    _pendingTzCompareItems = newItems
    _pendingTzCompareCommit = commitFn
    tzCompareShow.value = true
  }

  function onTzCompareConfirm(resolved: TzCompareRow[]) {
    tzCompareShow.value = false
    if (_tzCompareMode === 'rows') {
      _resolveTzChoicesFromDialog(resolved)
      return
    }
    for (const r of resolved) {
      const item = _pendingTzCompareItems[r.idx]
      if (!item) continue
      // 'catalog' — очищаем своё ТЗ, дальше действует каталожное (resetTzToCatalog
      // формула, см. utils/itemTz.ts); 'file' — оставляем как есть (tz_description
      // уже = текст из файла, см. maybeResolveTzCompare выше).
      if (r.choice === 'catalog') item.tz_description = null
    }
    const items = _pendingTzCompareItems
    const commit = _pendingTzCompareCommit
    _pendingTzCompareItems = []
    _pendingTzCompareCommit = null
    commit?.(items)
  }

  function onTzCompareCancel() {
    tzCompareShow.value = false
    if (_tzCompareMode === 'rows') {
      // Отмена сравнения (не всего импорта — confirm=true ещё не отправлен):
      // продолжаем с дефолтом «из файла» по всем строкам (владелец, п.3 плана —
      // то же поведение, как если бы строк с расхождением не было вовсе).
      _resolveTzChoicesFromDialog([])
      return
    }
    _pendingTzCompareItems = []
    _pendingTzCompareCommit = null
  }

  // ── Своё ТЗ при импорте — вариант для путей, которые шлют confirm=true
  // ПРЯМО на сервер (doSmartImport/doMappedImport, purchase-контекст: файл
  // парсится заново на backend, клиентских EditorItem ещё нет). Тот же диалог
  // и тот же критерий tzTextsDiffer, что у maybeResolveTzCompare выше
  // (ПРАВИЛО №6 — один компонент/одна проверка, другой способ применения
  // результата: Record<row_num, 'catalog'|'file'> уходит в tz_choices тела
  // запроса, backend/app/services/items_import_tz_choice.py::resolve_tz_description
  // решает окончательно). ──
  let _tzCompareMode: 'items' | 'rows' = 'items'
  let _pendingTzChoicesRowNums: number[] = []
  let _pendingTzChoicesResolve: ((choices: Record<string, 'catalog' | 'file'>) => void) | null = null

  function _resolveTzChoicesFromDialog(resolved: TzCompareRow[]) {
    const choices: Record<string, 'catalog' | 'file'> = {}
    for (const r of resolved) {
      const rowNum = _pendingTzChoicesRowNums[r.idx]
      if (rowNum != null) choices[String(rowNum)] = r.choice
    }
    const resolve = _pendingTzChoicesResolve
    _pendingTzChoicesResolve = null
    _pendingTzChoicesRowNums = []
    resolve?.(choices)
  }

  function resolveTzChoicesForPreviewRows(
    rows: Array<{ row?: number | null; item_name?: string | null; description?: string | null; catalog_description?: string | null }>,
  ): Promise<Record<string, 'catalog' | 'file'>> {
    const compareRows: TzCompareRow[] = []
    const rowNums: number[] = []
    for (const r of (rows || [])) {
      const catalogText = (r.catalog_description || '').toString().trim()
      const fileText = (r.description || '').toString().trim()
      if (r.row != null && catalogText && fileText && tzTextsDiffer(catalogText, fileText)) {
        compareRows.push({ idx: compareRows.length, itemName: r.item_name || '', catalogText, fileText, choice: 'file' })
        rowNums.push(r.row)
      }
    }
    if (!compareRows.length) return Promise.resolve({})
    return new Promise((resolve) => {
      _tzCompareMode = 'rows'
      _pendingTzChoicesRowNums = rowNums
      _pendingTzChoicesResolve = resolve
      tzCompareRows.value = compareRows
      tzCompareShow.value = true
    })
  }

  // P1-B «Перепривязка товара» переехала в useItemsCatalog.ts
  // (openRepickPicker/bindProductToItem, ПРАВИЛО №6, владелец 16.10.2026) —
  // кнопка-скрепка теперь открывает ОБЩЕЕ окно ProductPickerDialog.vue
  // (с фото и поиском), а не отдельный SingleProductPickerDialog.vue.

  const CRM_MAPPING_FIELDS: Record<string, string> = {
    item_name: 'Наименование позиции',
    quantity: 'Количество',
    unit: 'Ед. изм.',
    unit_price: 'Цена за ед.',
    total_price: 'Сумма',
  }

  const crmFieldSelectItems = [
    { title: 'Наименование позиции', value: 'item_name' },
    { title: 'Количество', value: 'quantity' },
    { title: 'Ед. изм.', value: 'unit' },
    { title: 'Цена за ед.', value: 'unit_price' },
    { title: 'Сумма', value: 'total_price' },
    { title: '— игнорировать', value: '_ignore' },
  ]

  const showMappingPanel = ref(false)
  const columnFieldMapping = ref<Record<string, string>>({})
  const columnMappingApplied = ref(false)

  // Layer 2: reactive proxy bundling the mutable UI state the ItemsImportWizard
  // child needs to two-way bind. Getters/setters delegate to the existing refs so
  // ALL business logic and state ownership stay in this composable (no duplication).
  const importWizardState = reactive({
    get isSmartMode() { return isSmartMode.value },
    set isSmartMode(v: boolean) { isSmartMode.value = v },
    get sourceMode() { return itemsSourceMode.value },
    set sourceMode(v: 'file' | 'url') { itemsSourceMode.value = v },
    get sourceUrl() { return itemsSourceUrl.value },
    set sourceUrl(v: string) { itemsSourceUrl.value = v },
    get fileList() { return itemsFileList.value },
    set fileList(v: File[] | File | null) { itemsFileList.value = v },
    get headerRow() { return itemsHeaderRow.value },
    set headerRow(v: number | null) { itemsHeaderRow.value = v },
    get detectedHeaderRow() { return itemsDetectedHeaderRow.value },
    set detectedHeaderRow(v: number | null) { itemsDetectedHeaderRow.value = v },
    get itemsImportFile() { return itemsImportFile.value },
    set itemsImportFile(v: File | null) { itemsImportFile.value = v },
    get importStep() { return importStep.value },
    set importStep(v: number) { importStep.value = v },
    get importSelectedSheet() { return importSelectedSheet.value },
    set importSelectedSheet(v: string) { importSelectedSheet.value = v },
    get dragMapping() { return dragMapping.value },
    set dragMapping(v: Record<string, number | null>) { dragMapping.value = v },
    get dragOverTarget() { return dragOverTarget.value },
    set dragOverTarget(v: string | null) { dragOverTarget.value = v },
    get smartImportFile() { return smartImportFile.value },
    set smartImportFile(v: File | null) { smartImportFile.value = v },
    get smartImportFileList() { return smartImportFileList.value },
    set smartImportFileList(v: File[] | File | null) { smartImportFileList.value = v },
    get smartImportSkipCatalog() { return smartImportSkipCatalog.value },
    set smartImportSkipCatalog(v: boolean) { smartImportSkipCatalog.value = v },
    get showMappingPanel() { return showMappingPanel.value },
    set showMappingPanel(v: boolean) { showMappingPanel.value = v },
    get columnFieldMapping() { return columnFieldMapping.value },
    set columnFieldMapping(v: Record<string, string>) { columnFieldMapping.value = v },
    get smartSheets() { return smartSheets.value },
    set smartSheets(v: any[]) { smartSheets.value = v },
    get smartSelectedSheet() { return smartSelectedSheet.value },
    set smartSelectedSheet(v: string) { smartSelectedSheet.value = v },
    get smartHeaderRow() { return smartHeaderRow.value },
    set smartHeaderRow(v: number | null) { smartHeaderRow.value = v },
    get smartDetectedHeaderRow() { return smartDetectedHeaderRow.value },
    set smartDetectedHeaderRow(v: number | null) { smartDetectedHeaderRow.value = v },
  })

  watch(smartImportPreview, (v) => {
    if (v) {
      columnFieldMapping.value = Object.fromEntries(Object.keys(CRM_MAPPING_FIELDS).map(f => [f, f]))
      columnMappingApplied.value = false
      showMappingPanel.value = false
    }
  })

  function onSmartFileChange(files: File[] | File | null) {
    const fileArr = Array.isArray(files) ? files : (files ? [files] : [])
    smartImportFile.value = fileArr[0] ?? null
    smartImportPreview.value = null
    smartImportResult.value = null
  }

  function applyColumnMapping() {
    if (!smartImportPreview.value) return
    const mapping = columnFieldMapping.value
    smartImportPreview.value = smartImportPreview.value.map(row => {
      const newRow: any = { ...row }
      for (const [field, src] of Object.entries(mapping)) {
        newRow[field] = src === '_ignore' ? null : (row[src as keyof typeof row] ?? null)
      }
      return newRow
    })
    columnMappingApplied.value = true
    showMappingPanel.value = false
  }

  // Дефект 2 (владелец, 2026-09-14): выбор пользователя по sum_mismatch для
  // smart-импорта в СУЩЕСТВУЮЩУЮ закупку без правки маппинга — тот путь
  // (см. doSmartImport ниже) заново шлёт файл на сервер, не читая
  // smartImportPreview.value, поэтому выбор нужно передать явно параметром.
  let _smartPidResolutions: Record<number, SumMismatchChoice> = {}

  /** Показывает диалог sum_mismatch (если есть warnings) и применяет выбор
   * пользователя прямо к строкам preview (общая логика для всех веток
   * smart-импорта — Правило №6, один обработчик на xlsx-nopid/xlsx-pid/
   * markitdown-fallback, а не три копии). */
  function _handleSmartPreviewWarnings(warnings: SumMismatchWarning[] | undefined) {
    _smartPidResolutions = {}
    if (!warnings || !warnings.length) return
    sumMismatchWarnings.value = warnings
    sumMismatchShow.value = true
    _pendingSumMismatchResolve = (resolutions) => {
      _smartPidResolutions = resolutions
      const rows = smartImportPreview.value || []
      for (const row of rows) {
        if (row && row.row != null) applySumMismatchChoice(row, resolutions[row.row])
      }
    }
  }

  async function doSmartPreview() {
    const isUrl = itemsSourceMode.value === 'url' || (!smartImportFile.value && !!itemsSourceUrl.value)
    if (!smartImportFile.value && !itemsSourceUrl.value) return

    if (!props.purchaseId) {
      // 27.4-26b: Wish / no-pid context — XLSX через нативный smart парсер (без sample-обрезки).
      // PDF/DOCX/HTML остаются на старом preview-flow (sample 5 строк → требует UI mapping).
      const fileName = (smartImportFile.value?.name || '').toLowerCase()
      const isXlsx = isUrl || fileName.endsWith('.xlsx') || fileName.endsWith('.xls')
      smartImportLoading.value = true
      smartImportPreview.value = null
      smartImportResult.value = null
      importTotalInFile.value = null
      importTruncated.value = false
      try {
        const fd = new FormData()
        if (isUrl && itemsSourceUrl.value) {
          fd.append('source_url', itemsSourceUrl.value.trim())
        } else if (smartImportFile.value) {
          fd.append('file', smartImportFile.value)
        }
        if (smartSelectedSheet.value) {
          fd.append('sheet_name', smartSelectedSheet.value)
        }
        if (smartHeaderRow.value != null && smartHeaderRow.value >= 1) {
          fd.append('header_row', String(smartHeaderRow.value))
        }
        const endpoint = isXlsx
          ? '/api/purchases/items/import-smart-nopid'
          : '/api/purchases/items/import-preview'
        const resp = await fetch(endpoint, {
          method: 'POST',
          headers: {} as HeadersInit,
          body: fd,
        })
        if (!resp.ok) {
          const err = await resp.json().catch(() => ({}))
          throw new Error(err.detail || err.message || `Ошибка ${resp.status}`)
        }
        const data = await resp.json()
        if (data.sheets) {
          smartSheets.value = data.sheets
          if (!smartSelectedSheet.value && data.sheets[0]) {
            smartSelectedSheet.value = data.sheets[0].name
            smartDetectedHeaderRow.value = (data.sheets[0].header_row_offset ?? 0) + 1
          }
        }
        if (isXlsx) {
          // /import-smart-nopid возвращает уже распарсенные позиции — без sample-slice
          smartImportPreview.value = data.preview || []
          smartImportColumns.value = ['item_name', 'quantity', 'unit', 'unit_price', 'total_price']
          importTotalInFile.value = data.total_in_file ?? null
          importTruncated.value = !!data.truncated
          _handleSmartPreviewWarnings(data.warnings)
          if (!smartImportPreview.value.length) showSnack('Позиции не распознаны', 'warning')
        } else {
          // PDF/DOCX/HTML: import-preview здесь используется ТОЛЬКО для заголовков
          // и автоопределения маппинга (sample — не более 5 строк, см. backend
          // purchase_items_import.py). Раньше превью строилось прямо из этого
          // sample — максимум 5 строк, и ещё одна терялась лишним
          // slice(headerOffset + 1), хотя sample уже начинается ПОСЛЕ строки
          // заголовка. Все строки файла теперь берутся через тот же
          // import-mapped-nopid, что и ручной маппинг (_fetchMappedImportNoPid,
          // Правило №6 — один механизм чтения строк, не два).
          const firstSheet = data.sheets?.[0]
          if (!firstSheet) { showSnack('Позиции не распознаны', 'warning'); return }
          const detectedMapping = firstSheet.is_upd && firstSheet.auto_mapping
            ? applyServerAutoMapping(firstSheet.auto_mapping)
            : autoDetectMapping(firstSheet.headers || [])
          if (detectedMapping['item_name'] === null || detectedMapping['item_name'] === undefined) {
            showSnack('Позиции не распознаны', 'warning')
            return
          }
          const headerOffset = firstSheet.header_row_offset ?? 0
          const mappedData = await _fetchMappedImportNoPid(
            smartImportFile.value, detectedMapping, headerOffset, firstSheet.name
          )
          const items: any[] = mappedData.items || []
          _handleSmartPreviewWarnings(mappedData.warnings)
          smartImportPreview.value = items
          smartImportColumns.value = Object.keys(detectedMapping).filter(k => detectedMapping[k] !== null)
          importTotalInFile.value = mappedData.total_in_file ?? null
          importTruncated.value = !!mappedData.truncated
          if (!items.length) showSnack('Позиции не распознаны', 'warning')
        }
      } catch (e: any) {
        showSnack(e.message || 'Ошибка распознавания', 'error')
      } finally {
        smartImportLoading.value = false
      }
      return
    }

    // Purchase context with pid
    smartImportLoading.value = true
    smartImportPreview.value = null
    smartImportResult.value = null
    importTotalInFile.value = null
    importTruncated.value = false
    try {
      const fd = new FormData()
      if (isUrl && itemsSourceUrl.value) {
        fd.append('source_url', itemsSourceUrl.value.trim())
      } else if (smartImportFile.value) {
        fd.append('file', smartImportFile.value)
      }
      if (smartSelectedSheet.value) {
        fd.append('sheet_name', smartSelectedSheet.value)
      }
      if (smartHeaderRow.value != null && smartHeaderRow.value >= 1) {
        fd.append('header_row', String(smartHeaderRow.value))
      }
      const resp = await fetch(`/api/purchases/${props.purchaseId}/items/import-smart?confirm=false`, {
        method: 'POST',
        headers: {} as HeadersInit,
        body: fd,
      })
      if (!resp.ok) {
        const err = await resp.json().catch(() => ({}))
        throw new Error(err.detail || err.message || `Ошибка ${resp.status}`)
      }
      const data = await resp.json()
      if (data.sheets) {
        smartSheets.value = data.sheets
        if (!smartSelectedSheet.value && data.sheets[0]) {
          smartSelectedSheet.value = data.sheets[0].name
          smartDetectedHeaderRow.value = (data.sheets[0].header_row_offset ?? 0) + 1
        }
      }
      // QR ФНС: чек сразу создан на сервере (без preview), закрываем диалог
      if (data.source === 'qr_fns') {
        showSnack(data.message || 'Чек импортирован по QR ФНС', 'success')
        emit('reload-requested')
        itemsImportDialog.value = false
        return
      }
      smartImportPreview.value = data.preview || []
      smartImportColumns.value = data.columns_found || []
      importTotalInFile.value = data.total_in_file ?? null
      importTruncated.value = !!data.truncated
      _handleSmartPreviewWarnings(data.warnings)
      if (data.warning) showSnack(data.warning, 'warning')
      if (!smartImportPreview.value.length) showSnack('Позиции не распознаны', 'warning')
    } catch (e: any) {
      showSnack(e.message || 'Ошибка распознавания', 'error')
    } finally {
      smartImportLoading.value = false
    }
  }

  // ── Product match review helpers ─────────────────────────────────────────────

  /** Commit items built from preview rows after product matching.
   *  resolved[i].product_id   — matched catalog id (or null → create_new)
   *  resolved[i].create_new   — true when backend should create a new catalog entry
   *  Both the "confirmed via dialog" and "bypass" paths share this commit logic.
   */
  function commitPreviewItems(resolved: ResolvedRow[]) {
    if (!smartImportPreview.value?.length) return
    const previewRows = smartImportPreview.value

    // Phase 27.1 D-02: contract items branch
    if (contractItemImportMode.value) {
      const newContractItems: ContractItem[] = previewRows.map((row, i) => ({
        id: 0,
        purchase_id: props.purchaseId || 0,
        source_item_id: null,
        contract_id: null,
        product_id: resolved[i]?.product_id ?? null,
        name: row.item_name || row.name || '',
        quantity: row.quantity ?? null,
        unit: row.unit ?? null,
        unit_price: row.unit_price ?? null,
        total: row.total_price ?? row.total ?? null,
        match_confirmed: resolved[i]?.product_id != null,
      }))
      localContractItems.value = newContractItems
      contractItemImportMode.value = false
      emitContractItemsUpdate()
      smartImportResult.value = { added: newContractItems.length, matched_catalog: resolved.filter(r => r.product_id != null).length, unmatched: resolved.filter(r => r.create_new).length }
      showSnack(`${newContractItems.length} позиций договора импортированы.`, 'info')
      itemsImportDialog.value = false
      return
    }

    // Normal items branch
    const newItems: EditorItem[] = previewRows.map((row, i) => {
      const res = resolved[i]
      const cand = res?.chosen_candidate ?? null
      // Владелец (2026-09-16): для wish/no-pid import-smart-nopid backend уже
      // сопоставил строку с каталогом ТОЧНЫМ совпадением имени (row.product_id,
      // см. purchase_items_import_smart.py) — этот exact-match главнее ручного
      // выбора из fuzzy-диалога (/products/match), второй источник для того же
      // product_id не заводим, просто отдаём приоритет более точному.
      const exactProductId: number | null = row.product_id ?? null
      const hasExact = exactProductId != null
      // P0-B: если привязан к каталогу через диалог — берём имя/описание/фото из кандидата
      const hasCatalog = hasExact || (res?.product_id != null && cand != null)
      const item: EditorItem = {
        _uid: nextUid(),
        product_id: hasExact ? exactProductId : (res?.product_id ?? null),
        // item_name: из каталога если привязан через диалог, иначе из xlsx
        // (exact-match не переименовывает строку — только фото/описание/ед.)
        item_name: (!hasExact && hasCatalog) ? (cand!.name || row.item_name || '') : (row.item_name || ''),
        // item_type: из каталога если есть (диалог), иначе из xlsx или дефолт
        item_type: (!hasExact && hasCatalog && cand!.item_type) ? cand!.item_type : (row.item_type || props.defaultItemType),
        // qty/unit_price/total_price ВСЕГДА из xlsx (unit — из каталога, если backend
        // сматчил строку точным именем — см. purchase_items_import_smart.py)
        quantity: row.quantity ?? null,
        unit: row.unit || props.defaultUnit,
        unit_price: row.unit_price ?? null,
        total_price: row.total_price ?? null,
        country_origin: props.defaultCountry,
        _selectedProduct: null,
        _photo_url: hasExact ? (row.photo_url ?? undefined) : (hasCatalog ? (cand!.photo_url ?? undefined) : undefined),
        // Своё ТЗ (из файла) и каталожная подсказка — РАЗДЕЛЬНО (план
        // item-tz-description.md, Этап Б, владелец 14.10.2026): row.description —
        // текст из файла (own tz_description, кандидат до окна сравнения — см.
        // maybeResolveTzCompare в commitPreviewItems ниже), row.catalog_description —
        // описание товара, найденного backend точным совпадением (exact-match,
        // см. purchase_items_import_smart.py/_mapped.py); если строка привязана
        // к каталогу через fuzzy-диалог (/products/match) — каталожная подсказка
        // берётся из выбранного кандидата (cand.description), backend её не знал.
        tz_description: (row.description || '').toString().trim() || null,
        _description: hasExact
          ? (row.catalog_description || undefined)
          : (hasCatalog && cand ? (cand.description ?? undefined) : undefined),
        _category: row.category || undefined,
        _product_type: row.product_type || undefined,
        _description_44fz: undefined,
        _price_meta: hasCatalog ? {
          price_updated_at: cand!.price_updated_at ?? null,
          price_source: cand!.price_source ?? null,
          price_source_ref: cand!.price_source_ref ?? null,
          price_freshness: cand!.price_freshness ?? null,
        } : null,
      }
      if (props.itemShape === 'purchase') {
        item.final_unit_price = null
        item.final_total = null
        // F-PLAN: импортированные строки сразу наследуют шапочную плановую позицию
        item.feo_planned_item_id = props.defaultFeoPlannedItemId ?? null
      }
      return item
    })
    // ── Detect duplicates by product_id ──────────────────────────────────────
    const productGroups = new Map<number, EditorItem[]>()
    for (const item of newItems) {
      if (item.product_id != null) {
        const pid = item.product_id
        if (!productGroups.has(pid)) productGroups.set(pid, [])
        productGroups.get(pid)!.push(item)
      }
    }
    const dupGroups: DupGroup[] = []
    for (const [pid, groupItems] of productGroups.entries()) {
      if (groupItems.length > 1) {
        dupGroups.push({
          product_id: pid,
          name: groupItems[0].item_name || `ID ${pid}`,
          items: groupItems.map(it => ({
            quantity: it.quantity ?? null,
            unit_price: it.unit_price ?? null,
            total_price: it.total_price ?? null,
          })),
          _choice: 'merge',
        })
      }
    }

    if (dupGroups.length > 0) {
      // Show dialog — commit will happen in onDupMergeConfirm
      _pendingMergeItems = newItems
      dupMergeGroups.value = dupGroups
      dupMergeShow.value = true
      // Store resolved count info for later snack
      ;(window as any).__pendingImportMatchedCount = resolved.filter(r => r.product_id != null).length
      itemsImportDialog.value = false
      return
    }

    // No duplicates — commit immediately (после окна сравнения ТЗ, если нужно —
    // maybeResolveTzCompare сама решает, показывать ли его, см. docstring выше).
    maybeResolveTzCompare(newItems, (finalItems) => {
      localItems.value.push(...finalItems)
      emitUpdate()
      const matchedCount = resolved.filter(r => r.product_id != null).length
      smartImportResult.value = { added: finalItems.length, matched_catalog: matchedCount, unmatched: finalItems.length - matchedCount }
      showSnack(`${finalItems.length} позиций добавлены в список.`, 'info')
      itemsImportDialog.value = false
    })
  }

  /** Handler for DuplicateMergeDialog @confirm */
  function onDupMergeConfirm(resolvedGroups: ResolvedGroup[]) {
    const mergeMap = new Map<number, ResolvedGroup>()
    for (const rg of resolvedGroups) {
      mergeMap.set(rg.product_id, rg)
    }

    // Build final items: for groups with choice=merge keep only merged item, else keep all
    const seenMerged = new Set<number>()
    const finalItems: EditorItem[] = []

    for (const item of _pendingMergeItems) {
      const pid = item.product_id
      if (pid == null) {
        finalItems.push(item)
        continue
      }
      const rg = mergeMap.get(pid)
      if (!rg || rg.choice === 'keep') {
        finalItems.push(item)
        continue
      }
      // merge choice — push merged item once
      if (!seenMerged.has(pid)) {
        seenMerged.add(pid)
        const mi = rg.mergedItem!
        finalItems.push({
          ...item,
          quantity: mi.quantity,
          unit_price: mi.unit_price,
          total_price: mi.total_price,
        })
      }
      // subsequent items in the same group are dropped
    }

    _pendingMergeItems = []
    // Окно сравнения ТЗ (если нужно) — ПОСЛЕ решения дублей, тем же единым
    // гейтом maybeResolveTzCompare, что и остальные пути импорта (ПРАВИЛО №6).
    maybeResolveTzCompare(finalItems, (items) => {
      localItems.value.push(...items)
      emitUpdate()
      const matchedCount = (window as any).__pendingImportMatchedCount ?? 0
      delete (window as any).__pendingImportMatchedCount
      smartImportResult.value = { added: items.length, matched_catalog: matchedCount, unmatched: items.length - matchedCount }
      showSnack(`${items.length} позиций добавлены в список.`, 'info')
    })
  }

  /** Handler for ProductMatchReviewDialog @confirm event */
  function onMatchConfirm(resolved: ResolvedRow[]) {
    matchReviewShow.value = false
    commitPreviewItems(resolved)
  }

  /** Handler for ProductMatchReviewDialog @cancel event */
  function onMatchCancel() {
    matchReviewShow.value = false
    // Do not commit anything — leave import dialog open so user sees the preview
  }

  async function doSmartImport() {
    if (!smartImportPreview.value?.length) return

    // If user applied custom column mapping OR no purchaseId, run product matching first
    if (columnMappingApplied.value || !props.purchaseId) {
      // TODO: contract items mode currently bypasses product matching (needs separate design)
      if (contractItemImportMode.value) {
        const bypassResolved = smartImportPreview.value.map(row => ({
          query: row.item_name || row.name || '',
          product_id: null as number | null,
          create_new: true,
        }))
        commitPreviewItems(bypassResolved)
        return
      }

      // «Не добавлять в каталог» (напр. авансовые платежи): позиции должны быть
      // один-в-один как в чеке. Сопоставление с каталогом не нужно — коммитим как есть,
      // без привязки и без диалога.
      if (smartImportSkipCatalog.value) {
        const skipResolved = smartImportPreview.value.map(row => ({
          query: row.item_name || '',
          product_id: null as number | null,
          create_new: false,
        }))
        commitPreviewItems(skipResolved)
        return
      }

      // Call /api/products/match to get suggestions, then show review dialog
      const queries: string[] = smartImportPreview.value.map(row => row.item_name || '')
      smartImportLoading.value = true
      try {
        const matchData = await apiFetch<{
          results: Array<{ query: string; status: 'auto' | 'suggest' | 'create'; candidates: MatchCandidate[] }>
        }>('/products/match', { method: 'POST', body: { queries } })
        matchReviewRows.value = matchData.results.map(r => ({ ...r, _choice: undefined }))
        matchReviewShow.value = true
      } catch (e: any) {
        // If match endpoint not available yet, fall back to direct commit without matching
        // TODO: remove fallback once /api/products/match is stable
        showSnack('Сопоставление с каталогом недоступно, позиции добавлены без привязки', 'warning')
        const fallbackResolved = smartImportPreview.value.map(row => ({
          query: row.item_name || '',
          product_id: null as number | null,
          create_new: true,
        }))
        commitPreviewItems(fallbackResolved)
      } finally {
        smartImportLoading.value = false
      }
      return
    }

    const isUrl = itemsSourceMode.value === 'url' || (!smartImportFile.value && !!itemsSourceUrl.value)
    if ((!smartImportFile.value && !itemsSourceUrl.value) || !props.purchaseId) return
    smartImportLoading.value = true
    try {
      // Окно сравнения ТЗ (план item-tz-description.md, Этап Б) — preview
      // (smartImportPreview.value, уже загруженный doSmartPreview) отдаёт
      // description/catalog_description раздельно; собираем выбор каталог/
      // файл ДО confirm=true (ПРАВИЛО №6 — тот же критерий/диалог, что и
      // остальные пути импорта, см. resolveTzChoicesForPreviewRows выше).
      const tzChoices = await resolveTzChoicesForPreviewRows(smartImportPreview.value || [])
      const fd = new FormData()
      if (isUrl && itemsSourceUrl.value) {
        fd.append('source_url', itemsSourceUrl.value.trim())
      } else if (smartImportFile.value) {
        fd.append('file', smartImportFile.value)
      }
      if (smartSelectedSheet.value) {
        fd.append('sheet_name', smartSelectedSheet.value)
      }
      if (smartHeaderRow.value != null && smartHeaderRow.value >= 1) {
        fd.append('header_row', String(smartHeaderRow.value))
      }
      fd.append('confirm', 'true')
      fd.append('skip_catalog', String(smartImportSkipCatalog.value))
      // Дефект 2 (владелец, 2026-09-14): этот путь заново парсит файл на
      // сервере (не читает smartImportPreview.value) — выбор пользователя
      // по sum_mismatch, сделанный в doSmartPreview, передаём явно.
      // 2026-09-17: тот же дефект, что и HTTP 414 у ФЭО-импорта — эти поля
      // раньше шли в query-строку POST'а; теперь в тело FormData вместе с
      // файлом (см. комментарий у _requestMappedImportPid выше).
      if (Object.keys(_smartPidResolutions).length) {
        fd.append('resolutions', JSON.stringify(_smartPidResolutions))
      }
      if (Object.keys(tzChoices).length) {
        fd.append('tz_choices', JSON.stringify(tzChoices))
      }
      const resp = await fetch(`/api/purchases/${props.purchaseId}/items/import-smart`, {
        method: 'POST',
        headers: {} as HeadersInit,
        body: fd,
      })
      if (!resp.ok) {
        const uploadMsg = uploadHttpErrorMessage(resp.status)
        if (uploadMsg) throw new Error(uploadMsg)
        const err = await resp.json().catch(() => ({}))
        throw new Error(err.detail || err.message || `Ошибка ${resp.status}`)
      }
      smartImportResult.value = await resp.json()
      if (smartImportResult.value!.added > 0) {
        showSnack(`Импортировано ${smartImportResult.value!.added} позиций`)
        emit('reload-requested')
      }
    } catch (e: any) {
      showSnack(e.message || 'Ошибка импорта', 'error')
    } finally {
      smartImportLoading.value = false
    }
  }

  // import-pdf-debug C3: скачать debug-отчёт для несработавшего файла
  async function downloadDebugReport() {
    if (!smartImportFile.value) return
    const fd = new FormData()
    fd.append('file', smartImportFile.value)
    try {
      const res = await fetch('/api/purchases/items/import-pdf-debug', {
        method: 'POST',
        headers: {} as HeadersInit,
        body: fd,
      })
      const data = await res.json()
      const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' })
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = `import-debug-${smartImportFile.value.name}.json`
      a.click()
      URL.revokeObjectURL(url)
    } catch (e) {
      showSnack('Не удалось получить debug-отчёт', 'error')
    }
  }

  function onItemsSheetSelected(sheetName: string) {
    importSelectedSheet.value = sheetName
    const sheet = importPreviewData.value?.sheets?.find((s: any) => s.name === sheetName)
    if (sheet) {
      itemsDetectedHeaderRow.value = (sheet.header_row_offset ?? 0) + 1
      itemsHeaderRow.value = null
      dragMapping.value = sheet.is_upd && sheet.auto_mapping
        ? applyServerAutoMapping(sheet.auto_mapping)
        : autoDetectMapping(sheet.headers || [])
      ignoredColumns.value = []
    }
  }

  function applyItemsHeaderRow() {
    void doImportPreview(true)
  }

  function onSmartSheetSelected(sheetName: string) {
    smartSelectedSheet.value = sheetName
    const sheet = smartSheets.value.find((s: any) => s.name === sheetName)
    if (sheet) {
      smartDetectedHeaderRow.value = (sheet.header_row_offset ?? 0) + 1
      smartHeaderRow.value = null
    }
    void doSmartPreview()
  }

  function applySmartHeaderRow() {
    void doSmartPreview()
  }

  return {
    // Excel import
    itemsImportDialog, isSmartMode, itemsSourceMode, itemsSourceUrl, itemsHeaderRow, itemsDetectedHeaderRow,
    itemsImportFile, itemsImportLoading, itemsImportResult,
    importStep, importPreviewData, importSelectedSheet, dragMapping, ignoredColumns,
    dragOverTarget, importError, TARGET_FIELDS, importTotalInFile, importTruncated,
    currentSheetData, currentSheetHeaders, mappingHasName, unmappedCount,
    isMapped, isIgnored, isTargetFilled, getColumnLabel, getSamples,
    onDragStart, onDropToTarget, onDropToUnresolved, unmapTarget, ignoreColumn,
    autoDetectMapping, openImportDialog, openSmartImportDialog, switchImportMode,
    closeImportDialog, doImportPreview, buildEditorItemFromRow, doMappedImport, doImportAllTables,
    onItemsSheetSelected, applyItemsHeaderRow, onSmartSheetSelected, applySmartHeaderRow,
    // Smart import
    smartImportFile, smartImportFileList, smartImportLoading, smartImportSkipCatalog,
    smartSheets, smartSelectedSheet, smartHeaderRow, smartDetectedHeaderRow,
    smartImportPreview, smartImportColumns, smartImportResult,
    onSmartFileChange, applyColumnMapping, doSmartPreview, doSmartImport, downloadDebugReport,
    CRM_MAPPING_FIELDS, crmFieldSelectItems, showMappingPanel, columnFieldMapping,
    columnMappingApplied, importWizardState,
    // Product match review
    matchReviewShow, matchReviewRows, onMatchConfirm, onMatchCancel, commitPreviewItems,
    // Duplicate merge
    dupMergeShow, dupMergeGroups, onDupMergeConfirm,
    // Sum-mismatch (Дефект 2, владелец 2026-09-14)
    sumMismatchShow, sumMismatchWarnings, onSumMismatchConfirm,
    // Своё ТЗ при импорте — окно сравнения с каталогом (план item-tz-description.md, Этап Б)
    tzCompareShow, tzCompareRows, onTzCompareConfirm, onTzCompareCancel,
  }
}
