import { computed, ref } from 'vue'
import { apiFetch } from '@/api'
import { useToast } from '@/composables/useToast'
import { DOC_TYPE_RU } from './useSubsidyTemplates'

export interface SamplePurchase {
  id: number
  label: string
  purchase_method?: string
  status?: string
}

interface EditorResponse {
  doc_type: string
  doc_label: string
  is_custom: boolean
  html: string
  sample_purchases: SamplePurchase[]
}

interface PreviewResponse {
  ok: boolean
  preview_html: string
  source_mode: 'purchase' | 'demo'
  purchase_id?: number | null
  purchase_label?: string
  error?: string | null
  warnings?: string[]
}

interface SaveHtmlResponse {
  ok: boolean
  doc_type: string
  filename?: string
  size?: number
}

export function useTemplateBuilder() {
  const toast = useToast()

  const loadingEditor = ref(false)
  const loadError = ref('')
  const saving = ref(false)
  const downloadingDocx = ref(false)
  const dirty = ref(false)

  const docLabel = ref('')
  const isCustom = ref(false)
  const samplePurchases = ref<SamplePurchase[]>([])
  const selectedPurchaseId = ref<number | null>(null)

  const previewHtml = ref('')
  const previewLoading = ref(false)
  const previewError = ref<string | null>(null)
  const previewWarnings = ref<string[]>([])

  let previewTimer: ReturnType<typeof setTimeout> | null = null
  let previewSeq = 0

  const purchaseOptions = computed(() => [
    { id: null, label: 'Демо-данные' },
    ...samplePurchases.value,
  ])

  function cleanup() {
    if (previewTimer) {
      clearTimeout(previewTimer)
      previewTimer = null
    }
  }

  async function runPreview(
    subsidyId: number | null,
    docType: string | null,
    getHtml: () => string,
    immediate = false,
  ) {
    if (!subsidyId || !docType) return
    if (immediate) cleanup()
    const reqId = ++previewSeq
    previewLoading.value = true

    try {
      const res = await apiFetch<PreviewResponse>(
        `/subsidies/${subsidyId}/templates/${docType}/preview`,
        {
          method: 'POST',
          body: { html: getHtml(), purchase_id: selectedPurchaseId.value } as any,
          suppressErrorDialog: true,
          background: true,
        },
      )
      if (reqId !== previewSeq) return
      previewWarnings.value = Array.isArray(res.warnings) ? res.warnings : []
      if (res.ok === false || res.error) {
        previewError.value = res.error || 'Ошибка рендера предпросмотра'
        if (res.preview_html) previewHtml.value = res.preview_html
      } else {
        previewError.value = null
        previewHtml.value = res.preview_html || ''
      }
    } catch (err: any) {
      if (reqId !== previewSeq) return
      previewError.value = err?.payload?.message || err?.message || 'Не удалось построить предпросмотр'
    } finally {
      if (reqId === previewSeq) previewLoading.value = false
    }
  }

  function schedulePreview(
    subsidyId: number | null,
    docType: string | null,
    getHtml: () => string,
  ) {
    cleanup()
    previewTimer = setTimeout(() => {
      void runPreview(subsidyId, docType, getHtml, false)
    }, 800)
  }

  async function loadEditorData(
    subsidyId: number,
    docType: string,
    applyInitialHtml: (html: string) => Promise<void>,
    getHtml: () => string,
  ) {
    loadingEditor.value = true
    loadError.value = ''
    previewError.value = null
    previewWarnings.value = []
    previewHtml.value = ''
    dirty.value = false

    try {
      const data = await apiFetch<EditorResponse>(
        `/subsidies/${subsidyId}/templates/${docType}/editor`,
      )
      docLabel.value = data.doc_label || docType
      isCustom.value = Boolean(data.is_custom)
      samplePurchases.value = Array.isArray(data.sample_purchases) ? data.sample_purchases : []
      selectedPurchaseId.value = null

      const initialHtml = data.html && data.html.trim() ? data.html : '<p><br></p>'
      await applyInitialHtml(initialHtml)
      void runPreview(subsidyId, docType, getHtml, true)
    } catch (err: any) {
      loadError.value = err?.payload?.message || err?.message || 'Не удалось загрузить конструктор шаблона'
    } finally {
      loadingEditor.value = false
    }
  }

  async function downloadTestDocx(
    subsidyId: number | null,
    docType: string | null,
    getHtml: () => string,
  ) {
    if (!subsidyId || !docType) return
    downloadingDocx.value = true
    try {
      const res = await fetch(
        `/api/subsidies/${subsidyId}/templates/${docType}/preview-docx`,
        {
          method: 'POST',
          credentials: 'same-origin',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ html: getHtml(), purchase_id: selectedPurchaseId.value }),
        },
      )
      if (!res.ok) {
        const errBody = await res.json().catch(() => ({}))
        const detail = errBody?.detail || `Ошибка генерации .docx (HTTP ${res.status})`
        throw new Error(typeof detail === 'string' ? detail : JSON.stringify(detail))
      }
      const blob = await res.blob()
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      const ruName = DOC_TYPE_RU[docType] || docType
      a.download = `Предпросмотр_${ruName}_субсидия_${subsidyId}.docx`
      a.click()
      URL.revokeObjectURL(url)
    } catch (err: any) {
      toast.addToast(err?.message || 'Ошибка скачивания тестового .docx', 'error')
    } finally {
      downloadingDocx.value = false
    }
  }

  async function saveTemplate(
    subsidyId: number | null,
    docType: string | null,
    getHtml: () => string,
    onSaved: () => void,
  ) {
    if (!subsidyId || !docType) return
    saving.value = true
    try {
      const res = await apiFetch<SaveHtmlResponse>(
        `/subsidies/${subsidyId}/templates/${docType}/save-html`,
        {
          method: 'POST',
          body: { html: getHtml() } as any,
        },
      )
      if (res.ok) {
        isCustom.value = true
        dirty.value = false
        toast.addToast('Шаблон сохранён', 'success')
        onSaved()
      }
    } catch (err: any) {
      toast.addToast(err?.payload?.message || err?.message || 'Ошибка сохранения шаблона', 'error')
    } finally {
      saving.value = false
    }
  }

  return {
    loadingEditor,
    loadError,
    saving,
    downloadingDocx,
    dirty,
    docLabel,
    isCustom,
    selectedPurchaseId,
    purchaseOptions,
    previewHtml,
    previewLoading,
    previewError,
    previewWarnings,
    loadEditorData,
    runPreview,
    schedulePreview,
    downloadTestDocx,
    saveTemplate,
    cleanup,
  }
}
