// Диалоги перед скачиванием документов: выбор закрывающих документов для СЗ на
// оплату/аванс (Phase 27.2-02) и выбор согласующих/инициатора перед скачиванием
// листа согласования или служебной записки. Вынесено из CreateOrderView.vue без
// изменения поведения — те же apiFetch-пути. downloadDoc() остаётся в
// CreateOrderView.vue и передаётся сюда колбэком.
import { computed, provide, ref, type ComputedRef, type InjectionKey, type Ref } from 'vue'
import { apiFetch } from '@/api'

export interface AcceptanceDocDisplayMeta {
  receipt_seller_name?: string | null
  receipt_total_sum?: number | null
  receipt_date?: string | null
  filename?: string | null
}

export const ACCEPTANCE_DOC_META_KEY: InjectionKey<Ref<AcceptanceDocDisplayMeta[]>> = Symbol('acceptanceDocMeta')

export interface DocApprover {
  id: number; role_name: string; full_name: string; order_num: number; is_default: boolean; can_initiate: boolean
}

interface OrgUserLike { id: number; full_name: string; short_name: string; position?: string | null; name?: string }

type DocType = 'service_note_procurement' | 'service_note_delivery' | 'service_note_payment' | 'service_note_advance' | 'approval_sheet'
type AcceptanceDocType = 'service_note_payment' | 'service_note_advance'

export function useDocPickerDialogs(
  form: Record<string, any>,
  purchaseId: ComputedRef<number | null>,
  acceptanceDocs: Ref<{ name: string; number: string; date: string; amount: number | null; file_id?: number | null; type?: string | null; receipt_id?: number | null; source?: string | null }[]>,
  orgUsersList: Ref<OrgUserLike[]>,
  loadOrgUsers: () => Promise<void>,
  currentUserId: number,
  pickerResponsibleName: Ref<string>,
  loadResponsiblePersonsList: () => Promise<void>,
  downloadDoc: (docType: string, extraParams?: string, loadingKey?: string) => Promise<void>,
  toShortName: (fullName: string) => string,
  options?: {
    isAdvanceMode?: Ref<boolean>
    showSnack?: (text: string, color?: string) => void
  },
) {
  // ── Phase 27.2-02: Acceptance doc picker (select closing docs before СЗ download) ──
  const acceptanceDocPickerDialog   = ref(false)
  const acceptanceDocPickerDocType  = ref<AcceptanceDocType>('service_note_payment')
  const acceptanceDocPickerSelected = ref<number[]>([])
  // pending initiator_id to append after acceptance doc selection
  const acceptanceDocPickerInitiatorId = ref<number | null>(null)
  // Свежие метаданные чеков/файлов для диалога выбора закрывающих документов (без мутации JSONB payload)
  const acceptanceDocMeta = ref<AcceptanceDocDisplayMeta[]>([])
  provide(ACCEPTANCE_DOC_META_KEY, acceptanceDocMeta)

  async function refreshAcceptanceDocsWithMeta() {
    if (!purchaseId.value) {
      acceptanceDocMeta.value = []
      return
    }
    try {
      const [purchaseRes, filesRes, receiptsRes] = await Promise.allSettled([
        apiFetch<any>(`/purchases/${purchaseId.value}`),
        apiFetch<any[]>(`/purchases/${purchaseId.value}/files`),
        apiFetch<any[]>(`/purchases/${purchaseId.value}/receipts`),
      ])

      const purchaseData = purchaseRes.status === 'fulfilled' ? purchaseRes.value : null
      const filesList: any[] =
        filesRes.status === 'fulfilled' && Array.isArray(filesRes.value)
          ? filesRes.value
          : (Array.isArray(purchaseData?.files) ? purchaseData.files : [])
      const receiptsList: any[] =
        receiptsRes.status === 'fulfilled' && Array.isArray(receiptsRes.value)
          ? receiptsRes.value
          : []

      const filesById = new Map<number, any>()
      const filesByName = new Map<string, any>()
      for (const f of filesList) {
        if (f?.id != null) filesById.set(Number(f.id), f)
        if (f?.filename) {
          const base = String(f.filename).split(/[/\\]/).pop() || String(f.filename)
          if (!filesByName.has(base)) filesByName.set(base, f)
        }
      }

      const receiptsById = new Map<number, any>()
      const receiptsByFd = new Map<string, any>()
      for (const r of receiptsList) {
        if (r?.id != null) receiptsById.set(Number(r.id), r)
        if (r?.fiscal_document_number != null && String(r.fiscal_document_number).trim() !== '') {
          const fd = String(r.fiscal_document_number).trim()
          if (!receiptsByFd.has(fd)) receiptsByFd.set(fd, r)
        }
      }

      const rawDocs: any[] = purchaseData
        ? (Array.isArray(purchaseData.acceptance_docs) ? purchaseData.acceptance_docs : [])
        : acceptanceDocs.value

      if (purchaseData) {
        if (rawDocs.length > 0) {
          acceptanceDocs.value = rawDocs.map((d: any) => ({
            name: d.name || d.type || '',
            number: d.number || '',
            date: d.date || '',
            amount: d.amount != null && d.amount !== '' ? Number(d.amount) : null,
            file_id: d.file_id || null,
            ...(d.type ? { type: d.type } : {}),
            ...(d.receipt_id != null ? { receipt_id: d.receipt_id } : {}),
            ...(d.source ? { source: d.source } : {}),
          }))
        } else {
          const hasNonEmpty = acceptanceDocs.value.some(
            d => d.name?.trim() || d.number?.trim() || d.date?.trim() || d.amount != null,
          )
          if (hasNonEmpty) {
            acceptanceDocs.value = [{ name: '', number: '', date: '', amount: null }]
          }
        }
      }

      const isAdvance = (purchaseData?.purchase_method ?? form.purchase_method) === 'advance'
      const headerContractorName: string | null =
        !isAdvance && purchaseData?.contractor_name ? String(purchaseData.contractor_name) : null

      acceptanceDocMeta.value = rawDocs.map((d: any) => {
        const docName = String(d?.name || d?.type || '').trim()
        const docNum = String(d?.number || '').trim()
        const isReceiptDoc = d?.source === 'receipt' || d?.receipt_id != null || docName === 'Чек'

        const matchedReceipt =
          (d?.receipt_id != null ? receiptsById.get(Number(d.receipt_id)) : undefined) ||
          (isReceiptDoc && docNum ? receiptsByFd.get(docNum) : undefined)

        let matchedFile = d?.file_id != null ? filesById.get(Number(d.file_id)) : undefined
        if (!matchedFile && isReceiptDoc) {
          const fd = matchedReceipt?.fiscal_document_number != null
            ? String(matchedReceipt.fiscal_document_number)
            : docNum
          if (fd) matchedFile = filesByName.get(`check_${fd}.png`)
          if (!matchedFile && matchedReceipt?.id != null) {
            matchedFile = filesByName.get(`check_${matchedReceipt.id}.png`)
          }
        }

        const sellerName =
          matchedFile?.receipt_seller_name ||
          matchedReceipt?.seller_name ||
          matchedReceipt?.retail_place ||
          (!isReceiptDoc ? headerContractorName : null) ||
          null

        const totalSum =
          d?.amount != null && d.amount !== ''
            ? Number(d.amount)
            : (matchedFile?.receipt_total_sum ?? (matchedReceipt?.total_sum != null ? Number(matchedReceipt.total_sum) : null))

        const receiptDate =
          d?.date ||
          matchedFile?.receipt_date ||
          (matchedReceipt?.receipt_datetime ? String(matchedReceipt.receipt_datetime).slice(0, 10) : null)

        const filename = matchedFile?.filename || null

        return {
          receipt_seller_name: sellerName,
          receipt_total_sum: totalSum,
          receipt_date: receiptDate,
          filename,
        }
      })
    } catch {
      acceptanceDocMeta.value = []
    }
  }

  async function openAcceptanceDocPicker(type: AcceptanceDocType, initiatorId: number | null) {
    await refreshAcceptanceDocsWithMeta()
    if (acceptanceDocs.value.length > 1) {
      acceptanceDocPickerDocType.value = type
      acceptanceDocPickerInitiatorId.value = initiatorId
      // Default: all selected
      acceptanceDocPickerSelected.value = acceptanceDocs.value.map((_, i) => i)
      acceptanceDocPickerDialog.value = true
    } else {
      // Single or zero docs — skip picker, download directly
      const params = initiatorId ? `?initiator_id=${initiatorId}` : ''
      await downloadDoc(type, params)
    }
  }

  async function confirmAcceptanceDocDownload() {
    acceptanceDocPickerDialog.value = false
    const type = acceptanceDocPickerDocType.value
    const initiatorId = acceptanceDocPickerInitiatorId.value
    const indices = [...acceptanceDocPickerSelected.value].sort((a, b) => a - b)
    const parts: string[] = []
    if (initiatorId) parts.push(`initiator_id=${initiatorId}`)
    if (indices.length && indices.length < acceptanceDocs.value.length) {
      parts.push(`doc_indices=${indices.join(',')}`)
    }
    await downloadDoc(type, parts.length ? `?${parts.join('&')}` : '')
  }

  // ── Doc picker (approver selection before download) ──
  const docPickerDialog      = ref(false)
  const docPickerType        = ref<DocType>('approval_sheet')
  const loadingDocApprovers  = ref(false)
  const docApprovers         = ref<DocApprover[]>([])
  const pickerApproverIds    = ref<number[]>([])
  const pickerInitiatorId    = ref<number | null>(null)
  const docApproversInitiators = computed(() => docApprovers.value.filter(a => a.can_initiate))

  // Список «кого можно указать инициатором служебной записки» — «штат»
  // организации субсидии, сокращённый по роли выбирающего (backend
  // app/services/service_note_initiators.py::initiator_candidate_ids,
  // правило владельца 14.10.2026). Без subsidyId — старое поведение
  // (себя + видимых через _get_visible_user_ids), для мест, где субсидия
  // ещё не выбрана.
  const actAsList = ref<OrgUserLike[]>([])
  async function loadActAsUsers(subsidyId?: number | string | null) {
    try {
      const qs = subsidyId ? `?subsidy_id=${subsidyId}` : ''
      const users = await apiFetch<any[]>(`/users/i-can-act-for${qs}`)
      actAsList.value = users
        .filter(u => u.full_name)
        .map(u => ({ id: u.id, full_name: u.full_name, short_name: toShortName(u.full_name), position: u.position }))
    } catch { actAsList.value = [] }
  }

  async function openDocPicker(type: DocType) {
    if (!purchaseId.value || !form.subsidy_id) {
      downloadDoc(type)
      return
    }
    if (options?.isAdvanceMode?.value && type.startsWith('service_note')) {
      const initiatorId: number | null = form.reimbursement_user_id ? Number(form.reimbursement_user_id) : null
      if (!initiatorId) {
        options?.showSnack?.('Укажите, кому возмещается аванс, в блоке «Основная информация»', 'warning')
        return
      }
      if (type === 'service_note_advance' && acceptanceDocs.value.length > 1) {
        await openAcceptanceDocPicker(type, initiatorId)
      } else {
        await downloadDoc(type, `?initiator_id=${initiatorId}`)
      }
      return
    }
    docPickerType.value = type
    docPickerDialog.value = true
    loadingDocApprovers.value = true
    // Pre-fill responsible person from the purchase form.
    // Приоритет: form.responsible_person (legacy строковое поле) → ФИО юзера из form.assigned_user_id.
    let prefillName = (form.responsible_person || '').trim()
    if (!prefillName && form.assigned_user_id) {
      const u = orgUsersList.value.find((x: any) => x.id === form.assigned_user_id)
      prefillName = (u?.full_name || u?.name || '').trim()
    }
    pickerResponsibleName.value = prefillName
    try {
      if (type.startsWith('service_note')) {
        // service_note: согласующие субсидии инициатору не нужны (служебка —
        // до согласования) — approvers не запрашиваем/не ждём, только пул
        // инициаторов (правило владельца, 14.10.2026, см. loadActAsUsers).
        docApprovers.value = []
        await Promise.all([
          loadActAsUsers(form.subsidy_id),
          orgUsersList.value.length ? Promise.resolve() : loadOrgUsers(),
        ])
        if (form.service_note_by && actAsList.value.find(u => u.id === form.service_note_by)) {
          pickerInitiatorId.value = form.service_note_by
        } else if (currentUserId && actAsList.value.find(u => u.id === currentUserId)) {
          pickerInitiatorId.value = currentUserId
        } else {
          pickerInitiatorId.value = null
        }
      } else {
        const [list] = await Promise.all([
          apiFetch<DocApprover[]>(`/subsidies/${form.subsidy_id}/approvers`),
          loadResponsiblePersonsList(),
          orgUsersList.value.length ? Promise.resolve() : loadOrgUsers(),
        ])
        docApprovers.value = list
        pickerApproverIds.value = list.filter(a => a.is_default).map(a => a.id)
      }
    } catch {
      docApprovers.value = []
    } finally {
      loadingDocApprovers.value = false
    }
  }

  async function confirmDocDownload() {
    // Capture values BEFORE closing dialog
    const type = docPickerType.value
    const approverIds = [...pickerApproverIds.value]
    const responsibleName = pickerResponsibleName.value
    const initiatorId = pickerInitiatorId.value
    docPickerDialog.value = false

    if (type === 'service_note_payment' || type === 'service_note_advance') {
      // Phase 27.2-02: если несколько закр.документов — показать picker
      await openAcceptanceDocPicker(type, initiatorId)
    } else if (type.startsWith('service_note')) {
      const params = initiatorId ? `?initiator_id=${initiatorId}` : ''
      await downloadDoc(type, params)
    } else {
      const parts: string[] = []
      if (approverIds.length) parts.push(`approver_ids=${approverIds.join(',')}`)
      if (responsibleName) parts.push(`responsible_name=${encodeURIComponent(responsibleName)}`)
      console.log('[DOC] approval_sheet params:', parts, 'approverIds:', approverIds)
      await downloadDoc('approval_sheet', parts.length ? `?${parts.join('&')}` : '')
    }
  }

  return {
    acceptanceDocPickerDialog, acceptanceDocPickerDocType, acceptanceDocPickerSelected, acceptanceDocPickerInitiatorId,
    openAcceptanceDocPicker, confirmAcceptanceDocDownload,
    docPickerDialog, docPickerType, loadingDocApprovers, docApprovers, pickerApproverIds, pickerInitiatorId,
    docApproversInitiators, actAsList, loadActAsUsers, openDocPicker, confirmDocDownload,
  }
}
