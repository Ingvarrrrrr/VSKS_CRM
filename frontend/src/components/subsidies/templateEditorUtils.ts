/**
 * DOM/Range/Canvas helpers for the visual document template builder.
 */

export function captureSelectionRange(editorEl: HTMLElement | null): Range | null {
  if (!editorEl) return null
  const sel = window.getSelection()
  if (!sel || sel.rangeCount === 0) return null
  const range = sel.getRangeAt(0)
  if (!editorEl.contains(range.commonAncestorContainer)) return null
  return range.cloneRange()
}

export function restoreSelectionRange(
  editorEl: HTMLElement | null,
  savedRange: Range | null,
): Range | null {
  if (!editorEl) return null
  editorEl.focus({ preventScroll: true })
  const sel = window.getSelection()
  if (!sel) return null

  if (savedRange && editorEl.contains(savedRange.commonAncestorContainer)) {
    const cloned = savedRange.cloneRange()
    sel.removeAllRanges()
    sel.addRange(cloned)
    return cloned
  }

  const fallback = document.createRange()
  fallback.selectNodeContents(editorEl)
  fallback.collapse(false)
  sel.removeAllRanges()
  sel.addRange(fallback)
  return fallback
}

export function insertTextAtRange(
  editorEl: HTMLElement | null,
  savedRange: Range | null,
  text: string,
): Range | null {
  const range = restoreSelectionRange(editorEl, savedRange)
  if (!range) return null

  range.deleteContents()
  const textNode = document.createTextNode(text)
  range.insertNode(textNode)

  const next = document.createRange()
  next.setStartAfter(textNode)
  next.collapse(true)
  const sel = window.getSelection()
  if (sel) {
    sel.removeAllRanges()
    sel.addRange(next)
  }
  return next.cloneRange()
}

export function insertNodeAtRange(
  editorEl: HTMLElement | null,
  savedRange: Range | null,
  node: Node,
): Range | null {
  const range = restoreSelectionRange(editorEl, savedRange)
  if (!range) return null

  range.deleteContents()
  range.insertNode(node)

  const next = document.createRange()
  next.setStartAfter(node)
  next.collapse(true)
  const sel = window.getSelection()
  if (sel) {
    sel.removeAllRanges()
    sel.addRange(next)
  }
  return next.cloneRange()
}

export function buildTableElement(rows: number, cols: number): HTMLTableElement {
  const safeRows = Math.max(1, Math.min(20, Math.round(rows) || 1))
  const safeCols = Math.max(1, Math.min(12, Math.round(cols) || 1))

  const table = document.createElement('table')
  table.style.borderCollapse = 'collapse'
  table.style.width = '100%'
  table.style.margin = '8px 0'

  const tbody = document.createElement('tbody')
  for (let r = 0; r < safeRows; r++) {
    const tr = document.createElement('tr')
    for (let c = 0; c < safeCols; c++) {
      const td = document.createElement('td')
      td.style.border = '1px solid #333'
      td.style.padding = '4px 6px'
      td.style.verticalAlign = 'top'
      td.innerHTML = '<br>'
      tr.appendChild(td)
    }
    tbody.appendChild(tr)
  }
  table.appendChild(tbody)
  return table
}

export function resizeImageFileToDataUrl(file: File, maxDim = 1200): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onerror = () => reject(new Error('Не удалось прочитать файл изображения'))
    reader.onload = () => {
      const rawUrl = String(reader.result || '')
      if (!rawUrl) {
        reject(new Error('Пустое изображение'))
        return
      }
      const img = new Image()
      img.onerror = () => reject(new Error('Файл не является корректным изображением'))
      img.onload = () => {
        if (img.width <= maxDim && img.height <= maxDim) {
          resolve(rawUrl)
          return
        }
        const scale = Math.min(maxDim / img.width, maxDim / img.height)
        const targetW = Math.max(1, Math.round(img.width * scale))
        const targetH = Math.max(1, Math.round(img.height * scale))
        const canvas = document.createElement('canvas')
        canvas.width = targetW
        canvas.height = targetH
        const ctx = canvas.getContext('2d')
        if (!ctx) {
          resolve(rawUrl)
          return
        }
        ctx.drawImage(img, 0, 0, targetW, targetH)
        const outMime = file.type === 'image/jpeg' ? 'image/jpeg' : 'image/png'
        const outUrl = outMime === 'image/jpeg'
          ? canvas.toDataURL('image/jpeg', 0.88)
          : canvas.toDataURL('image/png')
        resolve(outUrl)
      }
      img.src = rawUrl
    }
    reader.readAsDataURL(file)
  })
}

export function getCleanEditorHtml(editorEl: HTMLElement | null): string {
  if (!editorEl) return ''
  const clone = editorEl.cloneNode(true) as HTMLElement
  clone.querySelectorAll('[data-builder-selected]').forEach(el => {
    el.removeAttribute('data-builder-selected')
  })
  return clone.innerHTML
}
