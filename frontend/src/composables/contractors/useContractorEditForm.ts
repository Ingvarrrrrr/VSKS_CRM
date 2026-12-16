import { ref, computed, watch } from 'vue'
import { apiFetch } from '@/api'
import { composeAddress, parseAddress, hasAnyAddressPart, type AddressParts } from '@/utils/addressCompose'
import { useToast, type ToastType } from '@/composables/useToast'
import {
  type ContractorFull,
  type ContractorFormState,
  emptyForm,
  mergeCategories,
} from './contractorEditTypes'
import { useContractorInnLookup } from './useContractorInnLookup'

export function useContractorEditForm(
  props: { modelValue: boolean; contractorId: number | null; prefillInn?: string },
  emit: {
    (e: 'update:modelValue', value: boolean): void
    (e: 'saved', contractor: ContractorFull): void
  },
) {
  const saving = ref(false)
  const loadingContractor = ref(false)
  const formRef = ref()
  const editId = ref<number | null>(null)
  const form = ref<ContractorFormState>(emptyForm())

  const contractorCardFile = ref<File | null>(null)
  const contractorCardImporting = ref(false)

  const toast = useToast()
  function showSnack(text: string, color: ToastType = 'success') {
    toast.addToast(text, color)
  }

  const addressPartsModel = computed<AddressParts>({
    get: () => ({
      postal_code: form.value.address_postal_code,
      region: form.value.address_region,
      district: form.value.address_district,
      settlement_type: form.value.address_settlement_type,
      settlement: form.value.address_settlement,
      street: form.value.address_street,
      house: form.value.address_house,
      building: form.value.address_building,
      office: form.value.address_office,
    }),
    set: (val: AddressParts) => {
      form.value.address_postal_code = val.postal_code
      form.value.address_region = val.region
      form.value.address_district = val.district
      form.value.address_settlement_type = val.settlement_type
      form.value.address_settlement = val.settlement
      form.value.address_street = val.street
      form.value.address_house = val.house
      form.value.address_building = val.building
      form.value.address_office = val.office
      form.value.address = composeAddress(val)
    },
  })

  function resyncAddressPartsFromString(address: string) {
    const parsed = parseAddress(address)
    form.value.address_postal_code = parsed.postal_code
    form.value.address_region = parsed.region
    form.value.address_district = parsed.district
    form.value.address_settlement_type = parsed.settlement_type
    form.value.address_settlement = parsed.settlement
    form.value.address_street = parsed.street
    form.value.address_house = parsed.house
    form.value.address_building = parsed.building
    form.value.address_office = parsed.office
  }

  const lookup = useContractorInnLookup({ form, editId, resyncAddressPartsFromString })

  const allKnownCategories = ref<string[]>([])
  async function loadCategories() {
    try {
      allKnownCategories.value = await apiFetch<string[]>('/contractors/product-categories')
    } catch { /* ignore */ }
  }

  const categoryOptions = computed(() => [...new Set(allKnownCategories.value)].sort())
  const allCategoriesToggle = computed({
    get: () => form.value.manual_product_categories?.includes('Все') ?? false,
    set: (val: boolean) => {
      form.value.manual_product_categories = val ? ['Все'] : []
    },
  })

  async function importFromCardFile() {
    if (!contractorCardFile.value) return
    contractorCardImporting.value = true
    try {
      const fd = new FormData()
      fd.append('file', contractorCardFile.value)
      const data = await apiFetch<any>('/contractors/parse-file', { method: 'POST', body: fd })
      const fieldLabels: Record<string, string> = {
        name: 'Наименование', full_name: 'Полное наименование', inn: 'ИНН', kpp: 'КПП', ogrn: 'ОГРН',
        address: 'Адрес', postal_address: 'Почтовый адрес',
        phone: 'Телефон', email: 'Email', org_phone: 'Телефон организации', org_email: 'Email организации',
        signatory: 'Подписант', bik: 'БИК', settlement_account: 'Р/С',
        correspondent_account: 'К/С', bank_name: 'Банк', org_type: 'Тип',
        website: 'Сайт', okpo: 'ОКПО', okved: 'ОКВЭД', registration_date: 'Дата регистрации',
        treasury_account: 'Казначейский счёт', single_treasury_account: 'Единый казначейский счёт',
        personal_account: 'Лицевой счёт',
        signatory_position: 'Должность подписанта', signatory_basis: 'Основание',
        signatory_last_name: 'Фамилия подписанта', signatory_first_name: 'Имя подписанта',
        signatory_middle_name: 'Отчество подписанта',
      }
      const filled: string[] = []
      for (const [field, label] of Object.entries(fieldLabels)) {
        if (data[field]) {
          if (field === 'registration_date' && /^\d{2}\.\d{2}\.\d{4}$/.test(data[field])) {
            const [d, m, y] = data[field].split('.')
            ;(form.value as any)[field] = `${y}-${m}-${d}`
          } else {
            ;(form.value as any)[field] = field === 'inn' ? String(data[field]).trim() : data[field]
          }
          filled.push(label)
        }
      }
      if (data.address) resyncAddressPartsFromString(form.value.address)
      lookup.fnsMessage.value = filled.length ? `Заполнено из файла: ${filled.join(', ')}` : 'Файл прочитан, но данные не распознаны'
      lookup.fnsMessageType.value = filled.length ? 'success' : 'warning'
      contractorCardFile.value = null
    } catch (e: any) {
      lookup.fnsMessage.value = e.message || 'Ошибка чтения файла'
      lookup.fnsMessageType.value = 'error'
    } finally {
      contractorCardImporting.value = false
    }
  }

  function fillForm(c: ContractorFull) {
    editId.value = c.id
    form.value = {
      name: c.name,
      full_name: c.full_name || '',
      inn: (c.inn || '').trim(),
      kpp: c.kpp || '',
      address: c.address || '',
      address_postal_code: c.address_postal_code || '',
      address_region: c.address_region || '',
      address_district: c.address_district || '',
      address_settlement_type: c.address_settlement_type || '',
      address_settlement: c.address_settlement || '',
      address_street: c.address_street || '',
      address_house: c.address_house || '',
      address_building: c.address_building || '',
      address_office: c.address_office || '',
      contact_person: c.contact_person || '',
      phone: c.phone || '',
      org_phone: c.org_phone || '',
      email: c.email || '',
      org_email: c.org_email || '',
      bank_details: c.bank_details || '',
      signatory_last_name: c.signatory_last_name || '',
      signatory_first_name: c.signatory_first_name || '',
      signatory_middle_name: c.signatory_middle_name || '',
      signatory_basis: c.signatory_basis || '',
      postal_address: c.postal_address || '',
      ogrn: c.ogrn || '',
      settlement_account: c.settlement_account || '',
      bank_name: c.bank_name || '',
      bik: c.bik || '',
      correspondent_account: c.correspondent_account || '',
      org_type: c.org_type || '',
      manual_product_categories: mergeCategories(c.manual_product_categories || [], c.product_categories || []),
      passport_series: c.passport_series || '',
      passport_number: c.passport_number || '',
      passport_issuer: c.passport_issuer || '',
      passport_issued_date: c.passport_issued_date || '',
      snils: c.snils || '',
      registration_address: c.registration_address || '',
      birth_date: c.birth_date || '',
      website: c.website || '',
      registration_date: c.registration_date || '',
      okpo: c.okpo || '',
      okved: c.okved || '',
      treasury_account: c.treasury_account || '',
      single_treasury_account: c.single_treasury_account || '',
      personal_account: c.personal_account || '',
      signatory_position: c.signatory_position || '',
    }
    if (!hasAnyAddressPart(form.value) && (form.value.address || '').trim()) {
      resyncAddressPartsFromString(form.value.address)
    }
  }

  async function fillFromContractorId(id: number) {
    loadingContractor.value = true
    lookup.resetLookupState()
    try {
      const c = await apiFetch<ContractorFull>(`/contractors/${id}`)
      fillForm(c)
    } catch (e: any) {
      showSnack(e?.message || 'Не удалось загрузить контрагента', 'error')
      editId.value = null
      form.value = emptyForm()
    } finally {
      loadingContractor.value = false
    }
  }

  async function openExistingContractor() {
    if (!lookup.existingContractor.value) return
    const targetId = lookup.existingContractor.value.id
    lookup.existingContractor.value = null
    await fillFromContractorId(targetId)
  }

  function resetForAdd() {
    editId.value = null
    form.value = emptyForm()
    contractorCardFile.value = null
    lookup.resetLookupState()
    if (props.prefillInn) {
      form.value.inn = props.prefillInn.trim()
      if (lookup.isValidInn.value) lookup.lookupFns()
    }
  }

  async function onOpen() {
    loadCategories()
    contractorCardFile.value = null
    lookup.resetLookupState()
    if (props.contractorId) {
      await fillFromContractorId(props.contractorId)
    } else {
      resetForAdd()
    }
  }

  watch(() => props.modelValue, (open) => {
    if (open) {
      onOpen()
    } else {
      lookup.cancelDbSearch()
      lookup.dbMenuOpen.value = false
    }
  })

  watch(() => props.contractorId, (id) => {
    if (props.modelValue && id) fillFromContractorId(id)
  })

  async function save() {
    const { valid } = await formRef.value.validate()
    if (!valid) return
    if (lookup.isValidInn.value) {
      form.value.inn = lookup.cleanInn.value
    } else if (form.value.inn) {
      form.value.inn = form.value.inn.trim()
    }
    saving.value = true
    try {
      let saved: ContractorFull
      if (editId.value) {
        saved = await apiFetch<ContractorFull>(`/contractors/${editId.value}`, {
          method: 'PUT',
          body: form.value as any,
        })
        showSnack('Контрагент обновлён')
      } else {
        saved = await apiFetch<ContractorFull>('/contractors/', {
          method: 'POST',
          body: form.value as any,
        })
        showSnack('Контрагент добавлен')
      }
      emit('saved', saved)
      emit('update:modelValue', false)
    } catch (e: any) {
      const msg = e?.message || 'Ошибка сохранения'
      showSnack(msg.includes('ix_contractors_inn_unique') ? 'Контрагент с таким ИНН уже существует в базе' : msg, 'error')
    } finally {
      saving.value = false
    }
  }

  function close() {
    emit('update:modelValue', false)
  }

  return {
    saving, loadingContractor, formRef, editId, form,
    contractorCardFile, contractorCardImporting,
    addressPartsModel, categoryOptions, allCategoriesToggle,
    importFromCardFile, openExistingContractor, save, close,
    ...lookup,
  }
}
