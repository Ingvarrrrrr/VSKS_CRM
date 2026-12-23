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
let _okpd2BaseList: Okpd2Option[] | null = null
let _okpd2BasePromise: Promise<Okpd2Option[]> | null = null

const OKPD2_SECTION_NAMES: Record<string, string> = {
  A: 'Раздел A — Сельское, лесное и рыбное хозяйство',
  B: 'Раздел B — Продукция горнодобывающих производств',
  C: 'Раздел C — Продукция обрабатывающих производств',
  D: 'Раздел D — Электроэнергия, газ, пар и кондиционирование',
  E: 'Раздел E — Водоснабжение, водоотведение и отходы',
  F: 'Раздел F — Сооружения и строительные работы',
  G: 'Раздел G — Торговля оптовая и розничная',
  H: 'Раздел H — Услуги транспорта и складского хозяйства',
  I: 'Раздел I — Услуги гостиниц и общественного питания',
  J: 'Раздел J — Услуги в области информации и связи',
  K: 'Раздел K — Услуги финансовые и страховые',
  L: 'Раздел L — Услуги по операциям с недвижимостью',
  M: 'Раздел M — Услуги профессиональные, научные и технические',
  N: 'Раздел N — Услуги административные и вспомогательные',
  O: 'Раздел O — Госуправление и обеспечение безопасности',
  P: 'Раздел P — Услуги в области образования',
  Q: 'Раздел Q — Услуги в области здравоохранения и соцзащиты',
  R: 'Раздел R — Услуги в области искусства, развлечений и спорта',
  S: 'Раздел S — Услуги общественные и прочие услуги',
  T: 'Раздел T — Товары и услуги домашних хозяйств',
  U: 'Раздел U — Услуги экстерриториальных организаций',
}

const BASE_OKPD2_PREFIXES = [
  '01', '10', '14', '17', '20', '22', '26', '28', '31',
  '46', '49', '55', '56', '61', '68', '71', '82', '86', '95',
]

function inferOkpd2Section(code: string): string | null {
  const num = Number.parseInt(code.slice(0, 2), 10)
  if (!Number.isFinite(num)) return null
  if (num <= 3) return 'A'
  if (num <= 9) return 'B'
  if (num <= 33) return 'C'
  if (num === 35) return 'D'
  if (num <= 39) return 'E'
  if (num <= 43) return 'F'
  if (num <= 47) return 'G'
  if (num <= 53) return 'H'
  if (num <= 56) return 'I'
  if (num <= 63) return 'J'
  if (num <= 66) return 'K'
  if (num === 68) return 'L'
  if (num <= 75) return 'M'
  if (num <= 82) return 'N'
  if (num === 84) return 'O'
  if (num === 85) return 'P'
  if (num <= 88) return 'Q'
  if (num <= 93) return 'R'
  if (num <= 96) return 'S'
  if (num <= 98) return 'T'
  return 'U'
}

export function resolveOkpd2Group(opt: Pick<Okpd2Option, 'code' | 'section' | 'group'>): string {
  if (opt.group) return opt.group
  const sec = (opt.section || inferOkpd2Section(opt.code) || '').trim().toUpperCase()
  return (sec && OKPD2_SECTION_NAMES[sec]) || 'Прочие коды ОКПД2'
}

export function resolveKosguGroup(opt: Pick<KosguOption, 'code' | 'group'>): string {
  if (opt.group) return opt.group
  const clean = (opt.code || '').trim()
  if (clean.startsWith('2')) return '200 — Услуги и работы'
  if (clean.startsWith('3')) return '300 — Товары, материалы и ОС'
  return 'Прочие коды КОСГУ'
}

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

async function fetchOkpd2ByQuery(q: string, limit = 40): Promise<Okpd2Option[]> {
  const cacheKey = `${q}::${limit}`
  const cached = _okpd2QueryCache.get(cacheKey)
  if (cached) return cached

  const data = await apiFetch<Okpd2Option[]>(
    `/okpd2?q=${encodeURIComponent(q)}&limit=${limit}`,
    { background: true, suppressErrorDialog: true },
  )
  const list = Array.isArray(data) ? data : []
  _okpd2QueryCache.set(cacheKey, list)
  for (const opt of list) {
    if (opt?.code) _okpd2ByCode.set(opt.code, opt)
  }
  return list
}

async function loadBaseOkpd2List(): Promise<Okpd2Option[]> {
  if (_okpd2BaseList) return _okpd2BaseList
  if (_okpd2BasePromise) return _okpd2BasePromise

  _okpd2BasePromise = (async () => {
    try {
      let rows = await fetchOkpd2ByQuery('', 80).catch(() => [])
      if (!rows.length) {
        const chunks = await Promise.all(
          BASE_OKPD2_PREFIXES.map(prefix => fetchOkpd2ByQuery(prefix, 4).catch(() => [])),
        )
        const byCode = new Map<string, Okpd2Option>()
        for (const chunk of chunks) {
          for (const opt of chunk) {
            if (opt?.code && !byCode.has(opt.code)) byCode.set(opt.code, opt)
          }
        }
        rows = Array.from(byCode.values()).sort((a, b) => a.code.localeCompare(b.code))
      }
      for (const opt of rows) {
        if (opt?.code) _okpd2ByCode.set(opt.code, opt)
      }
      _okpd2BaseList = rows
      return rows
    } finally {
      _okpd2BasePromise = null
    }
  })()

  return _okpd2BasePromise
}

export function useAccountingCodesCatalog() {
  void loadAccountingCodesCatalog()

  const okpd2Options = ref<Okpd2Option[]>([])
  const okpd2Loading = ref(false)
  let _searchTimer: ReturnType<typeof setTimeout> | null = null
  let _latestQueryToken = 0

  function mergePinnedOption(list: Okpd2Option[], pinnedCode?: string | null): Okpd2Option[] {
    if (!pinnedCode) return list
    if (list.some(o => o.code === pinnedCode)) return list
    const known = _okpd2ByCode.get(pinnedCode) || okpd2Options.value.find(o => o.code === pinnedCode)
    return known ? [known, ...list] : list
  }

  async function ensureBaseOkpd2Loaded(pinnedCode?: string | null): Promise<void> {
    if (_okpd2BaseList) {
      okpd2Options.value = mergePinnedOption(_okpd2BaseList, pinnedCode)
      return
    }
    okpd2Loading.value = true
    try {
      const base = await loadBaseOkpd2List()
      okpd2Options.value = mergePinnedOption(base, pinnedCode)
    } catch {
      // Keep current options if base catalog fetch fails
    } finally {
      okpd2Loading.value = false
    }
  }

  async function ensureOkpd2Option(code: string | null | undefined): Promise<void> {
    const clean = (code || '').trim()
    if (!clean) return

    const existing = okpd2Options.value.find(o => o.code === clean)
    if (existing && existing.name && existing.name !== clean) return

    const cached = _okpd2ByCode.get(clean)
    if (cached && cached.name && cached.name !== clean) {
      if (!existing) okpd2Options.value = [cached, ...okpd2Options.value]
      return
    }

    let lookup = _pendingCodeLookups.get(clean)
    if (!lookup) {
      lookup = fetchOkpd2ByQuery(clean, 20)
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
    } else {
      okpd2Options.value = okpd2Options.value.map(o => (o.code === clean ? resolved : o))
    }
  }

  function showBaseOkpd2(pinnedCode?: string | null): void {
    if (_searchTimer) {
      clearTimeout(_searchTimer)
      _searchTimer = null
    }
    _latestQueryToken += 1
    if (_okpd2BaseList) {
      okpd2Options.value = mergePinnedOption(_okpd2BaseList, pinnedCode)
    } else {
      void ensureBaseOkpd2Loaded(pinnedCode)
    }
  }

  function searchOkpd2(q: string | null | undefined, pinnedCode?: string | null): void {
    if (_searchTimer) {
      clearTimeout(_searchTimer)
      _searchTimer = null
    }
    const query = (q || '').trim()
    if (query.length < 2) {
      showBaseOkpd2(pinnedCode)
      return
    }

    const cached = _okpd2QueryCache.get(`${query}::40`)
    if (cached) {
      okpd2Options.value = mergePinnedOption(cached, pinnedCode)
      return
    }

    const token = ++_latestQueryToken
    _searchTimer = setTimeout(async () => {
      okpd2Loading.value = true
      try {
        const list = await fetchOkpd2ByQuery(query, 40)
        if (token === _latestQueryToken) {
          okpd2Options.value = mergePinnedOption(list, pinnedCode)
        }
      } catch {
        // Keep current options on transient search failure
      } finally {
        if (token === _latestQueryToken) {
          okpd2Loading.value = false
        }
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
    showBaseOkpd2,
    ensureBaseOkpd2Loaded,
    ensureOkpd2Option,
  }
}
