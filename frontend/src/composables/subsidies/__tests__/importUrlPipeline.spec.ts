import { describe, it, expect, vi, beforeEach } from 'vitest'
import { ref } from 'vue'
import { useFeoImport } from '../useFeoImport'
import { useFactImport } from '../useFactImport'
import { FACT_IMPORT_TARGET_FIELDS } from '../factImportHelpers'

vi.mock('@/composables/useToast', () => ({
  useToast: () => ({
    addToast: vi.fn(),
  }),
}))

describe('importUrlPipeline — FEO -> Fact import seamless URL flow', () => {
  const dummyCtx: any = {
    selectedId: ref(42),
    allSubsidies: ref([{ id: 42, name: 'Субсидия 2026', is_sandbox: false }]),
    loadFeo: vi.fn(),
    syncFeoFilled: vi.fn(),
  }

  beforeEach(() => {
    vi.restoreAllMocks()
  })

  it('verifies new fact mapping fields exist in FACT_IMPORT_TARGET_FIELDS', () => {
    const keys = FACT_IMPORT_TARGET_FIELDS.map(f => f.key)
    expect(keys).toContain('responsible_person')
    expect(keys).toContain('event_name')
    expect(keys).toContain('subject')
    expect(keys).toContain('delivery_date')
    expect(keys).toContain('payment_doc_number')
    expect(keys).toContain('payment_doc_date')
    expect(keys).toContain('payment_purpose')
    expect(keys).toContain('order_no')
    expect(keys).toContain('purchase_no')
    expect(keys).toContain('contract_kind')
    expect(keys).toContain('inn')
    expect(keys).toContain('contract_number')
    expect(keys).toContain('contract_date')
  })

  it('executes FEO URL preview -> headerRow=5 -> dryRun -> commit -> openWizardWithUrl', async () => {
    const { feoImport, doFeoImport, doFeoMappedImport, closeFeoImport, feoDragMapping } = useFeoImport(dummyCtx)
    const { factImport, openWizardWithUrl, commitImport } = useFactImport()

    const fetchCalls: Array<{ url: string; body: FormData }> = []

    const jsonResponse = (data: any) => new Response(JSON.stringify(data), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    })

    global.fetch = vi.fn().mockImplementation(async (url: string | URL | Request, init?: RequestInit) => {
      const urlStr = String(url)
      const fd = init?.body as FormData
      fetchCalls.push({ url: urlStr, body: fd })

      if (urlStr.includes('/api/feo-categories/import-preview')) {
        return jsonResponse({
          sheets: [
            {
              name: 'ХО_План',
              header_row_offset: 4,
              headers: ['Субсидия', 'Уровень 2', 'Наименование позиции', 'Плановая сумма', 'Ответственный', 'Правильный статус', 'Фактическая сумма'],
              sample: [['Субсидия 1', 'Хозяйственные', 'Бумага А4', 1000, 'Иванов И.И.', 'Оплачено', 1000]],
            },
          ],
        })
      }

      if (urlStr.includes('/api/feo-categories/import-mapped')) {
        const isDryRun = fd.get('dry_run') === 'true'
        return jsonResponse({
          created: 1,
          updated: 0,
          skipped: 0,
          has_fact_columns: true,
          fact_rows: 5,
          warnings: [],
          errors: [],
        })
      }

      if (urlStr.includes('/preview')) {
        return jsonResponse({
          format: 'columns',
          sheet: 'ХО_План',
          header_row: 5,
          columns: [
            { index: 2, letter: 'C', header: 'Наименование позиции', field: 'plan_item_name' },
          ],
          rows: [],
          groups: [],
          existing_updates: [],
          totals: { rows: 1, purchases: 1, contract_amount: 1000, paid_amount: 1000, skipped: 0, existing_updates: 0 },
          warnings: [],
          statuses: [],
        })
      }

      if (urlStr.includes('/commit')) {
        return jsonResponse({
          run_id: 101,
          purchases_created: 1,
          payments_created: 1,
          contractors_created: 1,
          existing_matches_linked: 0,
          report_url: null,
        })
      }

      if (urlStr.includes('/runs/101')) {
        return jsonResponse({
          run: { id: 101, filename: 'cloud_spreadsheet.xlsx', sheet: 'ХО_План', user_name: 'test', created_at: '', status: 'committed', purchases_created: 1, payments_created: 1 },
          report: [],
        })
      }

      return jsonResponse({})
    }) as any

    // 1. Указываем URL и заголовок
    feoImport.sourceMode = 'url'
    feoImport.sourceUrl = 'https://docs.google.com/spreadsheets/d/test123'
    feoImport.headerRow = 5

    await doFeoImport()

    expect(feoImport.step).toBe(2)
    expect(feoImport.selectedSheet).toBe('ХО_План')
    expect(feoImport.detectedHeaderRow).toBe(5)

    // Проверяем, что в запрос ушел source_url и header_row
    const previewCall = fetchCalls.find(c => c.url.includes('/api/feo-categories/import-preview'))
    expect(previewCall?.body.get('source_url')).toBe('https://docs.google.com/spreadsheets/d/test123')
    expect(previewCall?.body.get('header_row')).toBe('5')

    // 2. dryRun проверка
    feoDragMapping.value = {
      subsidy: 0,
      lvl2: 1,
      lvl5: 2,
      row_plan_sum: 3,
      fact_status: 5,
      fact_amount: 6,
    }

    await doFeoMappedImport(true)
    expect(feoImport.dryResult).toBeTruthy()
    expect(feoImport.dryResult?.has_fact_columns).toBe(true)

    // 3. Боевой импорт плана
    await doFeoMappedImport(false)
    expect(feoImport.result).toBeTruthy()
    expect(feoImport.step).toBe(5)

    // 4. Бесшовный переход в useFactImport по ссылке
    const activeHeaderRow = feoImport.headerRow ?? feoImport.detectedHeaderRow
    await openWizardWithUrl(
      42,
      feoImport.sourceUrl,
      feoImport.selectedSheet,
      {
        plan_item_name: 2,
        plan_amount: 3,
        status_raw: 5,
        fact_amount: 6,
        responsible_person: 4,
      },
      activeHeaderRow,
    )

    expect(factImport.show).toBe(true)
    expect(factImport.sourceMode).toBe('url')
    expect(factImport.sourceUrl).toBe('https://docs.google.com/spreadsheets/d/test123')
    expect(factImport.selectedSheet).toBe('ХО_План')
    expect(factImport.headerRow).toBe(5)
    expect(factImport.mapping['responsible_person']).toBe(4)

    // 5. Загрузка факта по URL
    await commitImport()
    expect(factImport.commitResult?.purchases_created).toBe(1)
    expect(factImport.commitResult?.payments_created).toBe(1)
    expect(factImport.runDetail?.run?.id).toBe(101)
    expect(factImport.step).toBe(6)

    const commitCall = fetchCalls.find(c => c.url.includes('/commit'))
    expect(commitCall?.body.get('source_url')).toBe('https://docs.google.com/spreadsheets/d/test123')
    expect(commitCall?.body.get('sheet')).toBe('ХО_План')
    expect(commitCall?.body.get('header_row')).toBe('5')

    // 6. Сброс мастера ФЭО
    closeFeoImport()
    expect(feoImport.sourceMode).toBe('file')
    expect(feoImport.sourceUrl).toBe('')
    expect(feoImport.headerRow).toBeNull()
    expect(feoImport.detectedHeaderRow).toBeNull()
  })
})
