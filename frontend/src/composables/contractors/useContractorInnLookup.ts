import { ref, computed, type Ref } from 'vue'
import { apiFetch } from '@/api'
import { hasAnyAddressPart } from '@/utils/addressCompose'
import {
  type ContractorFull,
  type ContractorFormState,
  EGRUL_FIELDS,
  LOCAL_EXTRA_FIELDS,
  mergeCategories,
  extractCleanInn,
} from './contractorEditTypes'

interface InnLookupDeps {
  form: Ref<ContractorFormState>
  editId: Ref<number | null>
  resyncAddressPartsFromString: (address: string) => void
}

export function useContractorInnLookup({ form, editId, resyncAddressPartsFromString }: InnLookupDeps) {
  const fnsLoading = ref(false)
  const fnsMessage = ref('')
  const fnsMessageType = ref<'success' | 'info' | 'error' | 'warning'>('info')
  const existingContractor = ref<{ id: number; name: string } | null>(null)
  const lastLookupSource = ref<string>('')

  const dbSearchResults = ref<ContractorFull[]>([])
  const dbSearchLoading = ref(false)
  const dbSearchEmpty = ref(false)
  const dbMenuOpen = ref(false)
  const innInputFocused = ref(false)

  const npdCheckLoading = ref(false)
  const npdCheckMessage = ref('')
  const npdCheckMessageType = ref<'success' | 'info' | 'error' | 'warning'>('info')

  const egrulDiffDialog = ref(false)
  const egrulDiffSourceLabel = ref('ЕГРЮЛ')
  const egrulDiffItems = ref<{ label: string; old: string; new: string }[]>([])
  const egrulDiffPending = ref<Record<string, string>>({})

  const cleanInn = computed(() => extractCleanInn(form.value.inn))
  const isValidInn = computed(() => cleanInn.value.length === 10 || cleanInn.value.length === 12)
  const isInn12 = computed(() => cleanInn.value.length === 12)

  const innRules = [
    (v: string) => {
      const raw = (v || '').trim()
      if (!raw) return true
      const withoutPrefix = raw.replace(/^инн[\s:№-]*/i, '')
      if (/[a-zA-Zа-яА-ЯёЁ]/.test(withoutPrefix)) {
        return 'Выберите организацию из списка или введите числовой ИНН'
      }
      return true
    },
  ]

  let _searchTimer: ReturnType<typeof setTimeout> | null = null
  let _searchAbort: AbortController | null = null

  function cancelDbSearch() {
    if (_searchTimer) {
      clearTimeout(_searchTimer)
      _searchTimer = null
    }
    if (_searchAbort) {
      try { _searchAbort.abort() } catch { /* ignore */ }
      _searchAbort = null
    }
  }

  function resetLookupState() {
    cancelDbSearch()
    fnsMessage.value = ''
    npdCheckMessage.value = ''
    existingContractor.value = null
    lastLookupSource.value = ''
    dbSearchResults.value = []
    dbSearchEmpty.value = false
    dbMenuOpen.value = false
  }

  async function runDbSearch(query: string) {
    cancelDbSearch()
    const q = query.trim()
    if (q.length < 2) {
      dbSearchResults.value = []
      dbSearchEmpty.value = false
      dbMenuOpen.value = false
      return
    }
    const ctrl = new AbortController()
    _searchAbort = ctrl
    dbSearchLoading.value = true
    try {
      const items = await apiFetch<ContractorFull[]>(
        `/contractors/?search=${encodeURIComponent(q)}&limit=15`,
        { signal: ctrl.signal },
      )
      if (ctrl.signal.aborted) return
      const arr = Array.isArray(items) ? items : []
      dbSearchResults.value = arr
      dbSearchEmpty.value = arr.length === 0
      if (innInputFocused.value) {
        dbMenuOpen.value = true
      }
      if (isValidInn.value) {
        const match = arr.find(c => (c.inn || '').trim() === cleanInn.value && c.id !== editId.value)
        existingContractor.value = match ? { id: match.id, name: match.name || '' } : null
      }
    } catch (e: any) {
      if (e?.name !== 'AbortError') {
        dbSearchResults.value = []
        dbSearchEmpty.value = false
      }
    } finally {
      if (_searchAbort === ctrl) {
        _searchAbort = null
        dbSearchLoading.value = false
      }
    }
  }

  function onInnOrSearchInput(val: string | null) {
    const raw = val ?? ''
    let normalized = raw
    if (/^[\d\s]+$/.test(raw) && /\s/.test(raw)) {
      normalized = raw.replace(/\s+/g, '')
      form.value.inn = normalized
    } else if (val === null) {
      form.value.inn = ''
    }
    existingContractor.value = null
    lastLookupSource.value = ''

    const q = normalized.trim()
    cancelDbSearch()
    if (q.length < 2) {
      dbSearchResults.value = []
      dbSearchEmpty.value = false
      dbMenuOpen.value = false
      return
    }
    _searchTimer = setTimeout(() => {
      runDbSearch(q)
    }, 260)
  }

  function onInnFocus() {
    innInputFocused.value = true
    const q = (form.value.inn || '').trim()
    if (q.length >= 2 && (dbSearchResults.value.length > 0 || dbSearchEmpty.value)) {
      dbMenuOpen.value = true
    }
  }

  function onInnBlur() {
    innInputFocused.value = false
  }

  function selectDbContractor(c: ContractorFull) {
    cancelDbSearch()
    dbMenuOpen.value = false
    const copyKeys: (keyof ContractorFormState)[] = [
      'name', 'full_name', 'inn', 'kpp', 'address',
      'address_postal_code', 'address_region', 'address_district',
      'address_settlement_type', 'address_settlement', 'address_street',
      'address_house', 'address_building', 'address_office',
      'contact_person', 'phone', 'org_phone', 'email', 'org_email',
      'bank_details', 'signatory_basis', 'postal_address', 'ogrn',
      'settlement_account', 'bank_name', 'bik', 'correspondent_account',
      'org_type', 'website', 'registration_date', 'okpo', 'okved',
      'treasury_account', 'single_treasury_account', 'personal_account',
      'signatory_position', 'signatory_last_name', 'signatory_first_name', 'signatory_middle_name',
    ]
    for (const k of copyKeys) {
      const val = (c as any)[k]
      ;(form.value as any)[k] = typeof val === 'string' && k === 'inn' ? val.trim() : (val || '')
    }
    if (!hasAnyAddressPart(form.value) && (form.value.address || '').trim()) {
      resyncAddressPartsFromString(form.value.address)
    }
    if (!editId.value || !form.value.manual_product_categories.length) {
      form.value.manual_product_categories = mergeCategories(c.manual_product_categories || [], c.product_categories || [])
    }
    if (c.id && c.id !== editId.value) {
      existingContractor.value = { id: c.id, name: c.name || '' }
    } else {
      existingContractor.value = null
    }
    lastLookupSource.value = 'local'
    fnsMessage.value = `Реквизиты подтянуты из базы данных: «${c.name}»`
    fnsMessageType.value = 'success'
  }

  async function lookupFns(forceEgrul = false) {
    const inn = cleanInn.value
    if (inn.length !== 10 && inn.length !== 12) return
    form.value.inn = inn
    dbMenuOpen.value = false
    fnsLoading.value = true
    fnsMessage.value = ''
    try {
      let data = await apiFetch<Record<string, any>>(
        forceEgrul ? `/contractors/lookup-inn/${inn}?force_egrul=1` : `/contractors/lookup-inn/${inn}`,
      )
      if (!forceEgrul && data._source === 'local' && editId.value != null && data.id === editId.value) {
        data = await apiFetch<Record<string, any>>(`/contractors/lookup-inn/${inn}?force_egrul=1`)
      }

      const _src = (data as any)._source
      lastLookupSource.value = _src || ''
      const source = _src === 'local' ? 'нашей БД' : _src === 'npd' ? 'реестра самозанятых ФНС' : 'ЕГРЮЛ'

      if (_src === 'local' && (data as any).id && (data as any).id !== editId.value) {
        existingContractor.value = { id: (data as any).id, name: (data as any).name || '' }
      } else if (_src === 'local') {
        existingContractor.value = null
      }

      const fieldsToCheck = _src === 'local' ? [...EGRUL_FIELDS, ...LOCAL_EXTRA_FIELDS] : EGRUL_FIELDS
      const diffs: { label: string; old: string; new: string }[] = []
      const pending: Record<string, string> = {}
      const filledNow: string[] = []

      for (const { key, label } of fieldsToCheck) {
        const incoming = (data[key] || '').toString().trim()
        const current = ((form.value as any)[key] || '').toString().trim()
        if (incoming && incoming !== current) {
          if (!current) {
            ;(form.value as any)[key] = incoming
            filledNow.push(label)
            if (key === 'address') resyncAddressPartsFromString(incoming)
          } else {
            diffs.push({ label, old: current, new: incoming })
            pending[key] = incoming
          }
        }
      }

      if (_src === 'npd') {
        if (diffs.length) {
          egrulDiffSourceLabel.value = 'реестра самозанятых'
          egrulDiffItems.value = diffs
          egrulDiffPending.value = pending
          egrulDiffDialog.value = true
        }
        fnsMessage.value = (data as any)._notice || `ИНН найден в ${source}`
        fnsMessageType.value = 'warning'
        return
      }

      if (diffs.length > 0) {
        egrulDiffSourceLabel.value = _src === 'local' ? 'базы данных' : 'ЕГРЮЛ'
        egrulDiffItems.value = diffs
        egrulDiffPending.value = pending
        egrulDiffDialog.value = true
        fnsMessage.value = filledNow.length
          ? `Заполнено из ${source}: ${filledNow.join(', ')}. Подтвердите обновление отличающихся полей.`
          : `Получены данные из ${source}. Подтвердите обновление.`
        fnsMessageType.value = 'info'
        return
      }

      if (filledNow.length > 0) {
        fnsMessage.value = `Заполнено из ${source}: ${filledNow.join(', ')}`
        fnsMessageType.value = 'success'
      } else {
        fnsMessage.value = `Данные из ${source} совпадают с текущими — изменений нет`
        fnsMessageType.value = 'info'
      }
    } catch (e: any) {
      if (e?.payload?.code === 'INN_NOT_FOUND') {
        fnsMessage.value = e.payload.message
        fnsMessageType.value = 'warning'
      } else {
        fnsMessage.value = e.message || 'Ошибка запроса к ФНС'
        fnsMessageType.value = 'error'
      }
    } finally {
      fnsLoading.value = false
    }
  }

  function applyEgrulDiff() {
    for (const [key, val] of Object.entries(egrulDiffPending.value)) {
      ;(form.value as any)[key] = val
    }
    if ('address' in egrulDiffPending.value) {
      resyncAddressPartsFromString(egrulDiffPending.value.address)
    }
    fnsMessage.value = `Обновлено: ${egrulDiffItems.value.map(d => d.label).join(', ')}`
    fnsMessageType.value = 'success'
    egrulDiffDialog.value = false
  }

  async function checkNpdStatus() {
    if (!editId.value) return
    npdCheckLoading.value = true
    npdCheckMessage.value = ''
    try {
      const data = await apiFetch<{ ok: boolean; found: boolean; org_type: string | null; message: string }>(
        `/contractors/${editId.value}/check-npd-status`,
        { method: 'POST' },
      )
      if (data.found && data.org_type) form.value.org_type = data.org_type
      npdCheckMessage.value = data.message
      npdCheckMessageType.value = data.found ? 'success' : 'info'
    } catch (e: any) {
      npdCheckMessage.value = e?.payload?.hint || e?.payload?.message || e?.message || 'Ошибка проверки реестра самозанятых'
      npdCheckMessageType.value = 'error'
    } finally {
      npdCheckLoading.value = false
    }
  }

  return {
    fnsLoading, fnsMessage, fnsMessageType, existingContractor, lastLookupSource,
    dbSearchResults, dbSearchLoading, dbSearchEmpty, dbMenuOpen,
    npdCheckLoading, npdCheckMessage, npdCheckMessageType,
    egrulDiffDialog, egrulDiffSourceLabel, egrulDiffItems,
    cleanInn, isValidInn, isInn12, innRules,
    cancelDbSearch, resetLookupState,
    onInnOrSearchInput, onInnFocus, onInnBlur, selectDbContractor,
    lookupFns, applyEgrulDiff, checkNpdStatus,
  }
}
