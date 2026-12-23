import { onScopeDispose, ref } from 'vue'
import { apiFetch } from '@/api'
import type { DebitAccountOption, KosguOption, Okpd2Option } from '@/components/items/types'

interface AccountingCodesCatalogResponse {
  kosgu?: KosguOption[]
  debit_accounts?: DebitAccountOption[]
}

const kosguOptions = ref<KosguOption[]>([])
const debitAccountOptions = ref<DebitAccountOption[]>([])
const catalogLoading = ref(false)

let _catalogLoaded = false
let _catalogPromise: Promise<void> | null = null

const _okpd2QueryCache = new Map<string, Okpd2Option[]>()
const _okpd2ByCode = new Map<string, Okpd2Option>()
const _pendingCodeLookups = new Map<string, Promise<Okpd2Option | null>>()

export async function loadAccountingCodesCatalog(): Promise<void> {
  if (_catalogLoaded) return
  if (_catalogPromise) return _catalogPromise

  _catalogPromise = (async () => {
    catalogLoading.value = true
    try {
      const data = await apiFetch<AccountingCodesCatalogResponse>('/accounting-codes/catalog', {
        background: true,
        suppressErrorDialog: true,
      })
      kosguOptions.value = Array.isArray(data?.kosgu) ? data.kosgu : []
      debitAccountOptions.value = Array.isArray(data?.debit_accounts) ? data.debit_accounts : []
      _catalogLoaded = true
    } catch (err) {
      console.warn('[useAccountingCodesCatalog] failed to load catalog', err)
    } finally {
      catalogLoading.value = false
      _catalogPromise = null
    }
  })()

  return _catalogPromise
}

async function fetchOkpd2ByQuery(q: string): Promise<Okpd2Option[]> {
  const cached = _okpd2QueryCache.get(q)
  if (cached) return cached

  const data = await apiFetch<Okpd2Option[]>(
    `/okpd2?q=${encodeURIComponent(q)}&limit=20`,
    { background: true, suppressErrorDialog: true },
  )
  const list = Array.isArray(data) ? data : []
  _okpd2QueryCache.set(q, list)
  for (const opt of list) {
    if (opt?.code) _okpd2ByCode.set(opt.code, opt)
  }
  return list
}

export function useAccountingCodesCatalog() {
  void loadAccountingCodesCatalog()

  const okpd2Options = ref<Okpd2Option[]>([])
  const okpd2Loading = ref(false)
  let _searchTimer: ReturnType<typeof setTimeout> | null = null

  function mergePinnedOption(list: Okpd2Option[], pinnedCode?: string | null): Okpd2Option[] {
    if (!pinnedCode) return list
    if (list.some(o => o.code === pinnedCode)) return list
    const known = _okpd2ByCode.get(pinnedCode) || okpd2Options.value.find(o => o.code === pinnedCode)
    return known ? [known, ...list] : list
  }

  async function ensureOkpd2Option(code: string | null | undefined): Promise<void> {
    const clean = (code || '').trim()
    if (!clean) return

    const existing = okpd2Options.value.find(o => o.code === clean)
    if (existing && existing.name && existing.name !== clean) return

    const cached = _okpd2ByCode.get(clean)
    if (cached) {
      if (!existing) okpd2Options.value = [cached, ...okpd2Options.value]
      return
    }

    let lookup = _pendingCodeLookups.get(clean)
    if (!lookup) {
      lookup = fetchOkpd2ByQuery(clean)
        .then(rows => rows.find(r => r.code === clean) || null)
        .catch(() => null)
        .finally(() => { _pendingCodeLookups.delete(clean) })
      _pendingCodeLookups.set(clean, lookup)
    }

    const found = await lookup
    const resolved: Okpd2Option = found || { code: clean, name: clean }
    _okpd2ByCode.set(clean, resolved)
    if (!okpd2Options.value.some(o => o.code === clean)) {
      okpd2Options.value = [resolved, ...okpd2Options.value]
    }
  }

  function searchOkpd2(q: string | null | undefined, pinnedCode?: string | null): void {
    if (_searchTimer) {
      clearTimeout(_searchTimer)
      _searchTimer = null
    }
    const query = (q || '').trim()
    if (query.length < 2) {
      if (!query) okpd2Options.value = mergePinnedOption([], pinnedCode)
      return
    }

    const cached = _okpd2QueryCache.get(query)
    if (cached) {
      okpd2Options.value = mergePinnedOption(cached, pinnedCode)
      return
    }

    _searchTimer = setTimeout(async () => {
      okpd2Loading.value = true
      try {
        const list = await fetchOkpd2ByQuery(query)
        okpd2Options.value = mergePinnedOption(list, pinnedCode)
      } catch {
        // Keep current options on transient search failure
      } finally {
        okpd2Loading.value = false
      }
    }, 250)
  }

  onScopeDispose(() => {
    if (_searchTimer) {
      clearTimeout(_searchTimer)
      _searchTimer = null
    }
  })

  return {
    kosguOptions,
    debitAccountOptions,
    catalogLoading,
    loadCatalog: loadAccountingCodesCatalog,
    okpd2Options,
    okpd2Loading,
    searchOkpd2,
    ensureOkpd2Option,
  }
}
