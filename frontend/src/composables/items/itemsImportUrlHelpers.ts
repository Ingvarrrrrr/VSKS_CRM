// itemsImportUrlHelpers.ts — вспомогательные типы и функции для загрузки позиций по URL / файлу.
// Создан для соблюдения Правила №5 (< 500 строк).

export interface ItemsImportSourceState {
  sourceMode: 'file' | 'url'
  file: File | null
  fileList: File[] | File | null
  sourceUrl: string
  headerRow: number | null
  detectedHeaderRow: number | null
  selectedSheet: string
}

export function hasValidImportSource(
  sourceMode: 'file' | 'url',
  file: File | null,
  sourceUrl: string,
): boolean {
  if (sourceMode === 'url') {
    return !!sourceUrl && sourceUrl.trim().length > 0
  }
  return !!file
}

export function buildItemsImportFormData(opts: {
  sourceMode: 'file' | 'url'
  file: File | null
  sourceUrl: string
  sheetName?: string
  headerRow?: number | null
}): FormData {
  const fd = new FormData()
  if (opts.sourceMode === 'url' && opts.sourceUrl) {
    fd.append('source_url', opts.sourceUrl.trim())
  } else if (opts.file) {
    fd.append('file', opts.file)
  }
  if (opts.sheetName) {
    fd.append('sheet_name', opts.sheetName)
  }
  if (opts.headerRow != null && opts.headerRow >= 1) {
    fd.append('header_row', String(opts.headerRow))
  }
  return fd
}
