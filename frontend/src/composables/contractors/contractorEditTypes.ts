export interface ContractorFull {
  id: number
  name: string
  full_name?: string
  inn?: string
  kpp?: string
  address?: string
  address_postal_code?: string
  address_region?: string
  address_district?: string
  address_settlement_type?: string
  address_settlement?: string
  address_street?: string
  address_house?: string
  address_building?: string
  address_office?: string
  contact_person?: string
  phone?: string
  org_phone?: string
  email?: string
  org_email?: string
  bank_details?: string
  signatory?: string
  signatory_basis?: string
  postal_address?: string
  ogrn?: string
  settlement_account?: string
  bank_name?: string
  bik?: string
  correspondent_account?: string
  product_categories?: string[]
  manual_product_categories?: string[]
  org_type?: string
  passport_series?: string
  passport_number?: string
  passport_issuer?: string
  passport_issued_date?: string
  snils?: string
  registration_address?: string
  birth_date?: string
  website?: string
  registration_date?: string
  okpo?: string
  okved?: string
  treasury_account?: string
  single_treasury_account?: string
  personal_account?: string
  signatory_position?: string
  signatory_last_name?: string
  signatory_first_name?: string
  signatory_middle_name?: string
}

export type ContractorFormState = ReturnType<typeof emptyForm>

export const EGRUL_FIELDS: { key: string; label: string }[] = [
  { key: 'name',      label: 'Краткое наименование' },
  { key: 'full_name', label: 'Полное наименование' },
  { key: 'kpp',       label: 'КПП' },
  { key: 'ogrn',      label: 'ОГРН' },
  { key: 'address',   label: 'Адрес' },
  { key: 'org_type',  label: 'Форма организации' },
  { key: 'signatory_last_name',  label: 'Фамилия подписанта' },
  { key: 'signatory_first_name', label: 'Имя подписанта' },
  { key: 'signatory_middle_name', label: 'Отчество подписанта' },
  { key: 'signatory_position', label: 'Должность подписанта' },
  { key: 'signatory_basis', label: 'На основании чего действует' },
]

export const LOCAL_EXTRA_FIELDS: { key: string; label: string }[] = [
  { key: 'postal_address', label: 'Почтовый адрес' },
  { key: 'contact_person', label: 'Контактное лицо' },
  { key: 'phone', label: 'Телефон контактного лица' },
  { key: 'org_phone', label: 'Телефон организации' },
  { key: 'email', label: 'Email контактного лица' },
  { key: 'org_email', label: 'Email организации' },
  { key: 'settlement_account', label: 'Расчётный счёт' },
  { key: 'bank_name', label: 'Банк' },
  { key: 'bik', label: 'БИК' },
  { key: 'correspondent_account', label: 'Корр. счёт' },
  { key: 'bank_details', label: 'Банковские реквизиты' },
]

export function emptyForm() {
  return {
    name: '', full_name: '', inn: '', kpp: '', address: '',
    address_postal_code: '', address_region: '', address_district: '',
    address_settlement_type: '', address_settlement: '', address_street: '',
    address_house: '', address_building: '', address_office: '',
    contact_person: '', phone: '', email: '', org_phone: '', org_email: '', bank_details: '',
    signatory_basis: '', postal_address: '',
    ogrn: '', settlement_account: '', bank_name: '', bik: '', correspondent_account: '',
    org_type: '' as string | null,
    manual_product_categories: [] as string[],
    passport_series: '', passport_number: '', passport_issuer: '',
    passport_issued_date: '', snils: '', registration_address: '', birth_date: '',
    website: '', registration_date: '', okpo: '', okved: '',
    treasury_account: '', single_treasury_account: '', personal_account: '', signatory_position: '',
    signatory_last_name: '', signatory_first_name: '', signatory_middle_name: '',
  }
}

export function mergeCategories(manual: string[], auto: string[]): string[] {
  if (manual.includes('Все')) return ['Все']
  return [...new Set([...manual, ...auto])]
}

export function formatDbSearchSubtitle(c: Partial<ContractorFull>): string {
  const parts: string[] = []
  if (c.inn) parts.push(`ИНН ${c.inn}`)
  if (c.kpp) parts.push(`КПП ${c.kpp}`)
  if (c.org_type) parts.push(c.org_type)
  return parts.join(' · ') || 'ИНН не указан'
}

export function extractCleanInn(rawVal: string | null | undefined): string {
  const raw = (rawVal || '').trim()
  if (!raw) return ''
  const withoutPrefix = raw.replace(/^инн[\s:№-]*/i, '')
  if (/[a-zA-Zа-яА-ЯёЁ]/.test(withoutPrefix)) return ''
  return withoutPrefix.replace(/\D/g, '')
}
