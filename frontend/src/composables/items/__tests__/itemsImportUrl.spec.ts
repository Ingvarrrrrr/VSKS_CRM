import { describe, it, expect, vi, beforeEach } from 'vitest'
import { ref } from 'vue'
import { useItemsImport } from '../useItemsImport'

describe('itemsImportUrl — Google/Yandex URL import for items', () => {
  const dummyDeps: any = {
    props: {
      purchaseId: null,
      defaultItemType: 'товар',
      defaultUnit: 'шт',
      defaultCountry: 'Россия',
      itemShape: 'wish',
      defaultFeoPlannedItemId: null,
    },
    localItems: { value: [] },
    localContractItems: { value: [] },
    contractItemImportMode: { value: false },
    emitUpdate: vi.fn(),
    emitContractItemsUpdate: vi.fn(),
    emit: vi.fn(),
    showSnack: vi.fn(),
    nextUid: () => 'uid-1',
  }

  beforeEach(() => {
    vi.restoreAllMocks()
  })

  it('runs URL import preview -> sheet select -> header_row -> mapped import', async () => {
    const fetchCalls: Array<{ url: string; body: FormData }> = []

    global.fetch = vi.fn().mockImplementation(async (url: string | URL | Request, init?: RequestInit) => {
      const urlStr = String(url)
      const fd = init?.body as FormData
      fetchCalls.push({ url: urlStr, body: fd })

      if (urlStr.includes('/api/purchases/items/import-preview')) {
        return {
          ok: true,
          json: async () => ({
            sheets: [
              {
                name: 'Лист 1',
                header_row_offset: 0,
                headers: ['Наименование', 'Кол-во', 'Цена'],
                sample: [['Товар 1', 2, 500]],
              },
              {
                name: 'Лист 2 (Заявки)',
                header_row_offset: 2,
                headers: ['Наименование товара', 'Количество', 'Цена за ед.', 'Сумма'],
                sample: [['Бумага', 10, 300, 3000]],
              },
            ],
          }),
        }
      }

      if (urlStr.includes('/api/purchases/items/import-mapped-nopid')) {
        return {
          ok: true,
          text: async () => JSON.stringify({
            items: [
              { item_name: 'Бумага', quantity: 10, unit_price: 300, total_price: 3000 },
            ],
            added: 1,
            warnings: [],
          }),
          json: async () => ({
            items: [
              { item_name: 'Бумага', quantity: 10, unit_price: 300, total_price: 3000 },
            ],
            added: 1,
            warnings: [],
          }),
        }
      }

      return {
        ok: true,
        json: async () => ({}),
      }
    }) as any

    const composable = useItemsImport(dummyDeps)

    // 1. Указываем URL
    composable.importWizardState.sourceMode = 'url'
    composable.importWizardState.sourceUrl = 'https://disk.yandex.ru/d/testSpreadsheet'
    composable.importWizardState.headerRow = 3

    await composable.doImportPreview()

    expect(composable.importStep.value).toBe(2)
    expect(composable.importPreviewData.value?.sheets?.length).toBe(2)

    const previewCall = fetchCalls.find(c => c.url.includes('/api/purchases/items/import-preview'))
    expect(previewCall?.body.get('source_url')).toBe('https://disk.yandex.ru/d/testSpreadsheet')
    expect(previewCall?.body.get('header_row')).toBe('3')

    // 2. Смена листа
    composable.onItemsSheetSelected('Лист 2 (Заявки)')
    expect(composable.importSelectedSheet.value).toBe('Лист 2 (Заявки)')
    expect(composable.importWizardState.detectedHeaderRow).toBe(3) // offset 2 + 1
    expect(composable.importWizardState.headerRow).toBeNull()

    // 3. Ручной маппинг и импорт
    await composable.doMappedImport()

    const mappedCall = fetchCalls.find(c => c.url.includes('/api/purchases/items/import-mapped-nopid'))
    expect(mappedCall?.body.get('source_url')).toBe('https://disk.yandex.ru/d/testSpreadsheet')
    expect(mappedCall?.body.get('sheet_name')).toBe('Лист 2 (Заявки)')
  })

  it('runs smart import via URL with sheet and header row for purchase context', async () => {
    const purchaseDeps: any = {
      ...dummyDeps,
      props: {
        ...dummyDeps.props,
        purchaseId: 77,
        itemShape: 'purchase',
      },
    }

    const fetchCalls: Array<{ url: string; body: FormData }> = []

    global.fetch = vi.fn().mockImplementation(async (url: string | URL | Request, init?: RequestInit) => {
      const urlStr = String(url)
      const fd = init?.body as FormData
      fetchCalls.push({ url: urlStr, body: fd })

      if (urlStr.includes('/api/purchases/77/items/import-smart?confirm=false')) {
        return {
          ok: true,
          json: async () => ({
            preview: [{ item_name: 'Картридж', quantity: 5, unit_price: 2000, total_price: 10000 }],
            columns_found: ['item_name', 'quantity', 'unit_price', 'total_price'],
            sheets: [{ name: 'Основной', total_rows: 15, header_row_offset: 1 }],
            warnings: [],
          }),
        }
      }

      if (urlStr.includes('/api/purchases/77/items/import-smart') && !urlStr.includes('confirm=false')) {
        return {
          ok: true,
          json: async () => ({
            added: 1,
            matched_catalog: 1,
            unmatched: 0,
          }),
        }
      }

      return {
        ok: true,
        json: async () => ({}),
      }
    }) as any

    const composable = useItemsImport(purchaseDeps)
    composable.openSmartImportDialog()
    composable.importWizardState.sourceMode = 'url'
    composable.importWizardState.sourceUrl = 'https://docs.google.com/spreadsheets/d/purchaseTest'
    composable.importWizardState.smartHeaderRow = 2

    // Распознать
    await composable.doSmartPreview()
    expect(composable.smartImportPreview.value?.length).toBe(1)
    expect(composable.importWizardState.smartSheets?.length).toBe(1)

    const previewCall = fetchCalls.find(c => c.url.includes('/api/purchases/77/items/import-smart?confirm=false'))
    expect(previewCall?.body.get('source_url')).toBe('https://docs.google.com/spreadsheets/d/purchaseTest')
    expect(previewCall?.body.get('header_row')).toBe('2')

    // Добавить позиции
    await composable.doSmartImport()
    const commitCall = fetchCalls.find(c => c.url.includes('/api/purchases/77/items/import-smart') && !c.url.includes('confirm=false'))
    expect(commitCall?.body.get('source_url')).toBe('https://docs.google.com/spreadsheets/d/purchaseTest')
    expect(commitCall?.body.get('confirm')).toBe('true')
  })
})
