// Диалоги организации: создать / редактировать / привязать к контрагенту / удалить.
// Вынесено из HierarchyView.vue без изменения логики.
//
// «Новая организация» (2026-10-27): логика вынесена в composables/org/useOrgCreate.ts —
// единый механизм создания для Иерархии И страницы «Организации» (Правило №6, задание
// владельца: раньше «Организации» имели собственный, более бедный диалог создания).
// Этот композабл зовёт useOrgCreate внутри себя и ре-экспортирует те же имена, что были
// здесь раньше, чтобы HierarchyView.vue не пришлось переписывать.
import { ref, type Ref } from 'vue'
import { apiFetch } from '@/api'
import { useContractorsStore } from '@/stores/contractors'
import type { ToastType } from '@/composables/useToast'
import type { GraphData, OrgLite } from './hierarchyTypes'
import { useOrgCreate } from '@/composables/org/useOrgCreate'

export interface HierarchyOrgDialogsOptions {
  lastGraphData: Ref<GraphData | null>
  showSnack: (text: string, color?: ToastType) => void
  loadGraph: () => Promise<void>
  isSuperadmin: boolean
}

export function useHierarchyOrgDialogs(opts: HierarchyOrgDialogsOptions) {
  const contractorsStore = useContractorsStore()

  // ── New org — единый механизм, см. composables/org/useOrgCreate.ts ────────────
  const orgCreate = useOrgCreate({
    isSuperadmin: opts.isSuperadmin,
    showSnack: opts.showSnack,
    onCreated: () => opts.loadGraph(),
  })
  const newOrgShow = orgCreate.show
  const newOrgDialog = orgCreate.form
  const newOrgAccountId = orgCreate.accountId
  const newOrgAccountOptions = orgCreate.accountOptions
  const newOrgPoruchenieAccepted = orgCreate.poruchenieAccepted
  const newOrgEgrulLoading = orgCreate.egrulLoading
  const newOrgEgrulMessage = orgCreate.egrulMessage
  const newOrgEgrulMessageType = orgCreate.egrulMessageType
  const newOrgContractors = orgCreate.contractors
  const newOrgContractorId = orgCreate.contractorId
  const orgContractorFilter = orgCreate.contractorFilter
  const openNewOrgDialog = orgCreate.open
  const onNewOrgContractorSearch = orgCreate.onContractorSearch
  const onNewOrgContractorSelect = orgCreate.onContractorSelect
  const createNewOrg = orgCreate.createOrg
  const enrichNewOrgFromEgrul = orgCreate.enrichFromEgrul

  // ── Edit org ─────────────────────────────────────────────────────────────────
  const editOrgDialog = ref({ show: false, id: 0, name: '', full_name: '', inn: '', kpp: '', ogrn: '', address: '', signatory_last_name: '', signatory_first_name: '', signatory_middle_name: '', signatory_position: '', contractor_id: null as number | null })
  const editOrgContractors = ref<any[]>([])
  const editOrgContractorId = ref<number | null>(null)
  const editOrgNameDirty = ref(false)
  let _editOrgContractorSearchTimeout: any = null
  const editOrgEgrulLoading = ref(false)
  const editOrgEgrulMessage = ref('')
  const editOrgEgrulMessageType = ref<'success' | 'info' | 'error'>('info')

  function onEditOrgNameEdited() {
    editOrgNameDirty.value = true
  }

  function _mergeEditOrgContractors(list: any[]) {
    const existing = new Set(editOrgContractors.value.map((c: any) => c.id))
    for (const c of list) {
      if (!existing.has(c.id)) editOrgContractors.value.push(c)
    }
  }

  function onEditOrgContractorSearch(query: string) {
    clearTimeout(_editOrgContractorSearchTimeout)
    if (!query) {
      if (editOrgContractors.value.length === 0) {
        contractorsStore.search('', 50).then(_mergeEditOrgContractors)
      }
      return
    }
    if (query.length < 2) return
    _editOrgContractorSearchTimeout = setTimeout(async () => {
      const list = await contractorsStore.search(query, 50)
      _mergeEditOrgContractors(list)
    }, 300)
  }
  function onEditOrgContractorSelect(id: number | null) {
    const d = editOrgDialog.value
    if (!id) {
      d.contractor_id = null
      return
    }
    const c = editOrgContractors.value.find((x: any) => x.id === id) || contractorsStore.getById(id)
    if (!c) return
    d.contractor_id = id
    if (c.name && (!d.name.trim() || !editOrgNameDirty.value)) d.name = c.name
    d.full_name = c.full_name || ''
    d.inn = c.inn || ''
    d.kpp = c.kpp || ''
    d.ogrn = c.ogrn || ''
    d.address = c.address || ''
    d.signatory_position = c.signatory_position || ''
    d.signatory_last_name = c.signatory_last_name || ''
    d.signatory_first_name = c.signatory_first_name || ''
    d.signatory_middle_name = c.signatory_middle_name || ''
    if (c.signatory) (d as any).signatory = c.signatory
    editOrgEgrulMessage.value = ''
  }

  function onEditOrgContractorUnlink() {
    editOrgDialog.value.contractor_id = null
    editOrgContractorId.value = null
  }

  async function saveOrg() {
    try {
      const d = editOrgDialog.value as any
      await apiFetch(`/organizations/${d.id}`, {
        method: 'PUT',
        body: {
          name: d.name,
          full_name: d.full_name || null,
          inn: d.inn || null,
          kpp: d.kpp || null,
          ogrn: d.ogrn || null,
          address: d.address || null,
          signatory_last_name: d.signatory_last_name || null,
          signatory_first_name: d.signatory_first_name || null,
          signatory_middle_name: d.signatory_middle_name || null,
          signatory_position: d.signatory_position || null,
          contractor_id: d.contractor_id ?? null,
          roseltorg_token: d.roseltorg_token !== undefined ? d.roseltorg_token : undefined,
          fabrikant_login: d.fabrikant_login !== undefined ? d.fabrikant_login : undefined,
          fabrikant_password: d.fabrikant_password !== undefined ? d.fabrikant_password : undefined,
        },
      })
      editOrgDialog.value.show = false
      opts.showSnack('Организация обновлена')
      await opts.loadGraph()
    } catch (e: any) {
      opts.showSnack(e?.message || 'Ошибка сохранения', 'error')
    }
  }

  async function enrichEditOrgFromEgrul() {
    const inn = editOrgDialog.value.inn.trim()
    if (!inn || inn.length < 10) return
    editOrgEgrulLoading.value = true
    editOrgEgrulMessage.value = ''
    try {
      const data = await apiFetch<Record<string, any>>(`/contractors/lookup-inn/${inn}?force_egrul=1`)
      if (data._source === 'npd') {
        editOrgEgrulMessage.value = data._notice || `ИНН ${inn} — самозанятый, данных в ЕГРЮЛ нет`
        editOrgEgrulMessageType.value = 'warning'
        return
      }
      const d = editOrgDialog.value
      if (data.full_name) d.full_name = data.full_name
      if (data.kpp) d.kpp = data.kpp
      if (data.ogrn) d.ogrn = data.ogrn
      if (data.address) d.address = data.address
      if (data.signatory_last_name) d.signatory_last_name = data.signatory_last_name
      if (data.signatory_first_name) d.signatory_first_name = data.signatory_first_name
      if (data.signatory_middle_name) d.signatory_middle_name = data.signatory_middle_name
      if (data.signatory_position) d.signatory_position = data.signatory_position
      editOrgEgrulMessage.value = 'Данные обновлены из ЕГРЮЛ'
      editOrgEgrulMessageType.value = 'success'
    } catch (e: any) {
      if (e?.payload?.code === 'INN_NOT_FOUND') {
        editOrgEgrulMessage.value = e.payload.message
        editOrgEgrulMessageType.value = 'warning'
      } else {
        editOrgEgrulMessage.value = e?.message || 'Ошибка запроса к ФНС'
        editOrgEgrulMessageType.value = 'error'
      }
    } finally {
      editOrgEgrulLoading.value = false
    }
  }

  // Единая карточка контрагента (открывается по кнопке из диалога организации)
  const contractorDialog = ref({ show: false, contractorId: null as number | null })
  function openEditOrgContractorCard(contractorId: number) {
    contractorDialog.value = { show: true, contractorId }
  }

  function _applyOrgPayload(full: Record<string, any>) {
    editOrgDialog.value = {
      ...editOrgDialog.value,
      name: full.name || '',
      full_name: full.full_name || '',
      inn: full.inn || '',
      kpp: full.kpp || '',
      ogrn: full.ogrn || '',
      address: full.address || '',
      signatory_last_name: full.signatory_last_name || '',
      signatory_first_name: full.signatory_first_name || '',
      signatory_middle_name: full.signatory_middle_name || '',
      signatory_position: full.signatory_position || '',
      contractor_id: full.contractor_id ?? null,
      has_roseltorg_token: full.has_roseltorg_token,
      has_fabrikant_credentials: full.has_fabrikant_credentials,
      fabrikant_login: full.fabrikant_login ?? '',
      roseltorg_token: undefined,
      fabrikant_password: undefined,
    } as any
  }

  async function onContractorSaved() {
    contractorDialog.value.show = false
    await opts.loadGraph()
    if (editOrgDialog.value.show && editOrgDialog.value.id) {
      try {
        const full = await apiFetch<Record<string, any>>(`/organizations/${editOrgDialog.value.id}`)
        if (editOrgDialog.value.show && editOrgDialog.value.id === full.id) {
          _applyOrgPayload(full)
        }
      } catch { /* silent */ }
    }
  }

  // Двойной клик по орг-узлу графа → диалог редактирования организации
  // (внутри него можно отвязать/сменить контрагента или открыть карточку контрагента).
  async function openOrgDetail(org: OrgLite) {
    const o = org as any
    editOrgContractorId.value = null
    editOrgNameDirty.value = false
    editOrgDialog.value = {
      show: true, id: o.id,
      name: o.name || '', full_name: o.full_name || '',
      inn: o.inn || '', kpp: o.kpp || '', ogrn: o.ogrn || '',
      address: o.address || '',
      signatory_last_name: o.signatory_last_name || '',
      signatory_first_name: o.signatory_first_name || '',
      signatory_middle_name: o.signatory_middle_name || '',
      signatory_position: o.signatory_position || '',
      contractor_id: o.contractor_id ?? null,
    }
    editOrgEgrulMessage.value = ''
    try {
      const full = await apiFetch<Record<string, any>>(`/organizations/${o.id}`)
      if (editOrgDialog.value.show && editOrgDialog.value.id === o.id) {
        _applyOrgPayload(full)
      }
    } catch { /* fallback: keep graph node fields */ }
    // Best-effort prefill empty fields via lookup-inn (no force_egrul)
    if (!editOrgDialog.value.contractor_id && editOrgDialog.value.inn) {
      apiFetch<Record<string, any>>(`/contractors/lookup-inn/${editOrgDialog.value.inn.trim()}`).then(data => {
        const fill = (key: keyof typeof editOrgDialog.value, value: any) => {
          if (!((editOrgDialog.value as any)[key] || '').toString().trim() && value) {
            ;(editOrgDialog.value as any)[key] = value
          }
        }
        fill('full_name', data.full_name)
        fill('kpp', data.kpp)
        fill('ogrn', data.ogrn)
        fill('address', data.address)
        fill('signatory_last_name', data.signatory_last_name)
        fill('signatory_first_name', data.signatory_first_name)
        fill('signatory_middle_name', data.signatory_middle_name)
        fill('signatory_position', data.signatory_position)
      }).catch(() => { /* silent best-effort */ })
    }
  }

  // ── Delete org ───────────────────────────────────────────────────────────────
  const deleteOrgConfirm = ref<{ show: boolean; orgId: number | null; name: string; loading: boolean; impact: any | null; loadingImpact: boolean; forceAck: boolean }>({ show: false, orgId: null, name: '', loading: false, impact: null, loadingImpact: false, forceAck: false })

  async function deleteOrgNode(orgId: number, name: string) {
    deleteOrgConfirm.value = { show: true, orgId, name, loading: false, impact: null, loadingImpact: true, forceAck: false }
    try {
      const imp = await apiFetch(`/organizations/${orgId}/delete-impact`)
      deleteOrgConfirm.value.impact = imp
    } catch {
      deleteOrgConfirm.value.impact = null
    } finally {
      deleteOrgConfirm.value.loadingImpact = false
    }
  }
  async function confirmDeleteOrg() {
    const { orgId } = deleteOrgConfirm.value
    if (!orgId) return
    deleteOrgConfirm.value.loading = true
    try {
      const needsForce = !!deleteOrgConfirm.value.impact?.has_dependencies
      await apiFetch(`/organizations/${orgId}${needsForce ? '?force=true' : ''}`, { method: 'DELETE' })
      opts.showSnack('Организация удалена')
      deleteOrgConfirm.value.show = false
      await opts.loadGraph()
    } catch (e: any) {
      opts.showSnack(e?.message || 'Ошибка удаления организации', 'error')
    } finally {
      deleteOrgConfirm.value.loading = false
    }
  }

  return {
    contractorsStore,
    newOrgShow, newOrgDialog, newOrgAccountId, newOrgAccountOptions, newOrgPoruchenieAccepted, openNewOrgDialog,
    newOrgEgrulLoading, newOrgEgrulMessage, newOrgEgrulMessageType,
    newOrgContractors, newOrgContractorId, orgContractorFilter,
    onNewOrgContractorSearch, onNewOrgContractorSelect, createNewOrg, enrichNewOrgFromEgrul,
    editOrgDialog, editOrgContractors, editOrgContractorId,
    editOrgEgrulLoading, editOrgEgrulMessage, editOrgEgrulMessageType,
    onEditOrgContractorSearch, onEditOrgContractorSelect, onEditOrgContractorUnlink,
    onEditOrgNameEdited, openEditOrgContractorCard, saveOrg, enrichEditOrgFromEgrul,
    contractorDialog, onContractorSaved, openOrgDetail,
    deleteOrgConfirm, deleteOrgNode, confirmDeleteOrg,
  }
}
