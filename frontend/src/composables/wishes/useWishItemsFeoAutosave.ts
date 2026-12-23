// useWishItemsFeoAutosave.ts — ДЕФЕКТ 1 (владелец, 2026-08-20): автосохранение
// построчных ФЭО-правок (категория/плановая позиция), которые дочерние компоненты
// (FeoTreeSelect/FeoPlannedItemsSelect) пишут напрямую в wishForm.value.items,
// НЕЗАВИСИМО от readonly формы. Debounce 700мс → тихий PATCH /wishes/{id}/execution.
// Дословный перенос из WishesView.vue при разбиении файла — см. подробные
// комментарии по каждому решению в оригинале (git-история WishesView.vue).
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { isWishItemCategoryLockedByPlan, shouldKeepPlannedItemOnCategoryChange } from '@/utils/feoItemLock'
import type { WishesContext } from './useWishesContext'
import type { UseWishFormReturn } from './useWishForm'

export function useWishItemsFeoAutosave(deps: {
  ctx: WishesContext
  apiFetch: typeof import('@/api').apiFetch
  form: UseWishFormReturn
  reloadActiveTab: () => Promise<void>
  // Кандидаты «верхнего согласующего» зависят от субсидии заявки (бэк):
  // после смены субсидии список кандидатов на бэке меняется, список во
  // WishFormDialog.vue нужно обновить — без этого вызова старый список
  // держится до переоткрытия диалога (тот же класс бага, что и в
  // useWishForm.ts::saveWish при создании черновика).
  reloadApproverCandidates?: () => Promise<void>
}) {
  const { ctx, apiFetch, form, reloadActiveTab, reloadApproverCandidates } = deps
  const { showSnack } = ctx
  const { wishForm, editingWishId, editingWish, wishFeoSelected, wishFormSavedSnapshot, wishPayloadSnapshotJson } = form

  const wishItemsFeoSnapshot = ref<Map<number, { feo_category_id: number | null; feo_planned_item_id: number | null }>>(new Map())
  const wishFeoPerItemSnapshot = ref<boolean>(false)
  const wishExecutionSnapshot = ref<{ executor_id: number | null; execution_deadline: string | null }>({
    executor_id: null,
    execution_deadline: null,
  })

  function snapshotWishItemsFeo() {
    const m = new Map<number, { feo_category_id: number | null; feo_planned_item_id: number | null }>()
    for (const it of wishForm.value.items as any[]) {
      if (it.id != null) {
        m.set(it.id, {
          feo_category_id: it.feo_category_id ?? null,
          feo_planned_item_id: it.feo_planned_item_id ?? null,
        })
      }
    }
    wishItemsFeoSnapshot.value = m
    wishFeoPerItemSnapshot.value = !!wishForm.value.feo_per_item
    wishExecutionSnapshot.value = {
      executor_id: wishForm.value.executor_id ?? null,
      execution_deadline: wishForm.value.execution_deadline || null,
    }
  }

  const wishItemsFeoDirtyList = computed(() => {
    const out: { id: number; feo_category_id: number | null; feo_planned_item_id: number | null }[] = []
    for (const it of wishForm.value.items as any[]) {
      if (it.id == null) continue
      const before = wishItemsFeoSnapshot.value.get(it.id)
      if (!before) continue
      const catId = it.feo_category_id ?? null
      const planId = it.feo_planned_item_id ?? null
      if (before.feo_category_id !== catId || before.feo_planned_item_id !== planId) {
        out.push({ id: it.id, feo_category_id: catId, feo_planned_item_id: planId })
      }
    }
    return out
  })
  const wishItemsFeoDirty = computed(() => wishItemsFeoDirtyList.value.length > 0)

  let feoAutosaveTimer: ReturnType<typeof setTimeout> | null = null
  const feoAutosavePending = ref(false)
  const feoAutosaveSaving = ref(false)
  let feoAutosaveInFlight: Promise<boolean> | null = null

  const feoAutosaveApplicable = computed(() =>
    !!editingWishId.value && ['submitted', 'approved'].includes((wishForm.value as any).status)
  )

  const wishFeoHeaderDirty = computed(() =>
    !!editingWishId.value && (
      wishForm.value.feo_per_item !== wishFeoPerItemSnapshot.value ||
      (!wishForm.value.feo_per_item && (wishFeoSelected.value ?? null) !== (wishForm.value.feo_category_id ?? null))
    )
  )

  const wishExecutionDirty = computed(() =>
    !!editingWishId.value && (
      (wishForm.value.executor_id ?? null) !== wishExecutionSnapshot.value.executor_id ||
      (wishForm.value.execution_deadline || null) !== wishExecutionSnapshot.value.execution_deadline
    )
  )

  function feoExecutionItemsPayload(): { id: number; feo_category_id: number | null; feo_planned_item_id: number | null }[] {
    const isAdv = editingWish.value?.source === 'advance_report'
    const effectivePerItem = !!wishForm.value.feo_per_item
    return wishItemsFeoDirtyList.value.map(it => {
      const fullItem = (wishForm.value.items as any[]).find((x: any) => x.id === it.id) || it
      const targetCatId = (effectivePerItem || (!isAdv && isWishItemCategoryLockedByPlan(fullItem, true)))
        ? it.feo_category_id
        : (wishFeoSelected.value ?? null)
      let targetPlannedId = it.feo_planned_item_id
      if (!isAdv && targetPlannedId != null && !shouldKeepPlannedItemOnCategoryChange(fullItem)) {
        const plannedRow = form.wishPlannedResiduals.value?.find(p => p.kind === 'planned_item' && p.id === targetPlannedId)
        const matches = plannedRow != null && targetCatId != null && (
          plannedRow.category_id === targetCatId || (plannedRow.ancestor_ids || []).includes(targetCatId)
        )
        if (plannedRow ? !matches : (form.wishPlannedResiduals.value?.length ?? 0) > 0) {
          targetPlannedId = null
        }
      }
      return {
        id: it.id,
        feo_category_id: targetCatId,
        feo_planned_item_id: targetPlannedId,
      }
    })
  }

  function applyFeoExecutionSuccess(sentFeoCategoryId: number | null | undefined, serverWish?: any) {
    if (sentFeoCategoryId != null) wishForm.value.feo_category_id = sentFeoCategoryId
    if (Array.isArray(serverWish?.items)) {
      const serverById = new Map<number, any>(serverWish.items.map((si: any) => [si.id, si]))
      for (const it of wishForm.value.items as any[]) {
        if (it.id != null && serverById.has(it.id)) {
          const si = serverById.get(it.id)
          it.feo_category_id = si.feo_category_id ?? null
          it.feo_node_id = si.feo_category_id ?? null
          it.feo_planned_item_id = si.feo_planned_item_id ?? null
          if (si.planned_item_auto_created !== undefined) {
            it.planned_item_auto_created = Boolean(si.planned_item_auto_created)
          }
          if (si.over_plan !== undefined) {
            it.over_plan = Boolean(si.over_plan)
          }
        }
      }
    }
    if (editingWish.value && serverWish) {
      if (serverWish.executor_id !== undefined) (editingWish.value as any).executor_id = serverWish.executor_id
      if (serverWish.execution_deadline !== undefined) (editingWish.value as any).execution_deadline = serverWish.execution_deadline
    }
    snapshotWishItemsFeo()
    wishFormSavedSnapshot.value = wishPayloadSnapshotJson()
  }

  function describeFeoExecutionError(e: any, headerWasDirty: boolean): string {
    const msg = e?.payload?.message ?? e?.detail ?? e?.message ?? 'не удалось сохранить'
    const status = e?.status != null ? ` (HTTP ${e.status})` : ''
    const hint = headerWasDirty
      ? ' Смена категории ФЭО заявки НЕ сохранена — категория позиции и выбранная категория заявки разошлись. Проверьте категорию/плановую позицию у товара и нажмите «Сохранить ФЭО» ещё раз.'
      : ''
    return `${msg}${status}.${hint}`
  }

  function scheduleFeoAutosave() {
    feoAutosavePending.value = true
    if (feoAutosaveTimer) clearTimeout(feoAutosaveTimer)
    feoAutosaveTimer = setTimeout(() => {
      feoAutosaveTimer = null
      void runFeoAutosave()
    }, 700)
  }

  // Правки построчного ФЭО пишутся напрямую в объекты wishForm.value.items дочерними
  // компонентами — wishItemsFeoDirtyList уже computed поверх этого, пересчитывается на
  // каждое изменение. Не планируем автосейв вовсе, если статус не submitted/approved.
  watch(() => wishItemsFeoDirtyList.value, (list) => {
    if (list.length > 0 && feoAutosaveApplicable.value) scheduleFeoAutosave()
  })
  watch(wishFeoHeaderDirty, (dirty) => {
    if (dirty && feoAutosaveApplicable.value) scheduleFeoAutosave()
  })
  watch(wishExecutionDirty, (dirty) => {
    if (dirty && feoAutosaveApplicable.value && !form.wishDialogLoading.value) scheduleFeoAutosave()
  })
  // Если пока тикал debounce статус заявки перестал быть submitted/approved — гасим
  // таймер без отправки: сработавший PATCH всё равно был бы отклонён backend'ом 400-й.
  watch(feoAutosaveApplicable, (applicable) => {
    if (!applicable && feoAutosaveTimer) {
      clearTimeout(feoAutosaveTimer)
      feoAutosaveTimer = null
      feoAutosavePending.value = false
    }
  })

  async function runFeoAutosave(): Promise<boolean> {
    feoAutosavePending.value = false
    if (feoAutosaveInFlight) {
      const prevOk = await feoAutosaveInFlight
      if (!prevOk) return false
    }
    if (!feoAutosaveApplicable.value) return true
    if (!editingWishId.value) return true
    const headerDirty = wishFeoHeaderDirty.value
    const executionDirty = wishExecutionDirty.value
    const itemsDirty = wishItemsFeoDirtyList.value.length > 0
    if (!itemsDirty && !headerDirty && !executionDirty) return true
    const body: any = {}
    if (itemsDirty) {
      body.items = feoExecutionItemsPayload()
    }
    if (headerDirty) {
      body.feo_per_item = wishForm.value.feo_per_item
      if (!wishForm.value.feo_per_item && wishFeoSelected.value != null) {
        body.feo_category_id = wishFeoSelected.value
      }
    }
    if (executionDirty) {
      body.executor_id = wishForm.value.executor_id ?? null
      body.execution_deadline = wishForm.value.execution_deadline || null
    }
    feoAutosaveSaving.value = true
    const p = (async (): Promise<boolean> => {
      try {
        const res = await apiFetch<any>(`/wishes/${editingWishId.value}/execution`, {
          method: 'PATCH',
          body: JSON.stringify(body),
          suppressErrorDialog: true,
        })
        applyFeoExecutionSuccess(headerDirty ? body.feo_category_id : undefined, res)
        if (itemsDirty || headerDirty) {
          showSnack(headerDirty ? 'ФЭО заявки и позиций сохранено' : 'ФЭО сохранено', 'success', { duration: 2000 })
        } else {
          showSnack('Исполнитель / срок исполнения сохранены', 'success', { duration: 2000 })
        }
        return true
      } catch (e: any) {
        showSnack(`Автосохранение не удалось: ${describeFeoExecutionError(e, headerDirty)}`, 'error')
        return false
      } finally {
        feoAutosaveSaving.value = false
        feoAutosaveInFlight = null
      }
    })()
    feoAutosaveInFlight = p
    return p
  }

  async function flushFeoAutosave(): Promise<boolean> {
    if (feoAutosaveTimer) {
      clearTimeout(feoAutosaveTimer)
      feoAutosaveTimer = null
      feoAutosavePending.value = false
    }
    if (feoAutosaveInFlight) {
      const ok = await feoAutosaveInFlight
      if (!ok) return false
    }
    if (wishItemsFeoDirtyList.value.length === 0 && !wishFeoHeaderDirty.value && !wishExecutionDirty.value) return true
    return runFeoAutosave()
  }

  onBeforeUnmount(() => {
    if (feoAutosaveTimer) clearTimeout(feoAutosaveTimer)
  })

  const savingExecution = ref(false)
  async function saveExecution() {
    if (!editingWishId.value) { showSnack('Сначала сохраните заявку', 'warning'); return }
    if (feoAutosaveTimer) { clearTimeout(feoAutosaveTimer); feoAutosaveTimer = null; feoAutosavePending.value = false }
    if (feoAutosaveInFlight) await feoAutosaveInFlight
    savingExecution.value = true
    try {
      const body: any = {
        executor_id: wishForm.value.executor_id,
        execution_deadline: wishForm.value.execution_deadline || null,
        event_id: wishForm.value.event_id,
        feo_category_id: wishFeoSelected.value || wishForm.value.feo_category_id,
        feo_per_item: wishForm.value.feo_per_item,
        assigned_to: wishForm.value.assigned_to,
      }
      if (wishItemsFeoDirtyList.value.length > 0) {
        body.items = feoExecutionItemsPayload()
      }
      const res = await apiFetch<any>(`/wishes/${editingWishId.value}/execution`, {
        method: 'PATCH',
        body: JSON.stringify(body),
      })
      showSnack('Сохранено: исполнитель / срок / мероприятие / ФЭО / получатель')
      applyFeoExecutionSuccess(body.feo_category_id, res)
      await reloadActiveTab()
    } catch (e: any) {
      showSnack(`Ошибка: ${describeFeoExecutionError(e, wishFeoHeaderDirty.value)}`, 'error')
    } finally {
      savingExecution.value = false
    }
  }

  // Быстрое сохранение поля «На чьё имя будет заявка» без полного saveExecution
  async function saveAssignedTo(val: number | null) {
    if (!editingWishId.value) return
    try {
      await apiFetch(`/wishes/${editingWishId.value}/execution`, {
        method: 'PATCH',
        body: JSON.stringify({ assigned_to: val }),
      })
      if (editingWish.value) editingWish.value.assigned_to = val as number
      showSnack('Исполнитель обновлён')
      await reloadActiveTab()
    } catch (e: any) {
      showSnack(`Ошибка: ${e?.payload?.message || e?.message || 'не удалось сохранить'}`, 'error')
    }
  }

  // Жалоба владельца (30.09): согласующий в submitted-заявке менял «Мероприятие»
  // в поле карточки «Дополнительно», но там нет иного механизма сохранения —
  // главная кнопка «Сохранить» скрыта (isWishEditable=false), а полный
  // saveExecution() заодно шлёт feo_category_id, из-за чего бэкенд требует право
  // wish.edit_feo даже у того, кто просто ставит мероприятие. Точечный PATCH,
  // тот же канал/эндпоинт, что и saveAssignedTo — без лишнего поля.
  async function saveEventId(val: number | null) {
    if (!editingWishId.value) return
    try {
      await apiFetch(`/wishes/${editingWishId.value}/execution`, {
        method: 'PATCH',
        body: JSON.stringify({ event_id: val }),
      })
      if (editingWish.value) (editingWish.value as any).event_id = val
      showSnack('Мероприятие обновлено')
      await reloadActiveTab()
    } catch (e: any) {
      showSnack(`Ошибка: ${e?.payload?.message || e?.message || 'не удалось сохранить'}`, 'error')
    }
  }

  // Владелец (2026-09-30, инцидент РЕЕ-2026-00973/заявка №95): согласующий
  // (право wish.edit_feo) может пересмотреть субсидию заявки-компаньона
  // авансового отчёта — тот же точечный PATCH /execution, что и у
  // saveEventId/saveAssignedTo, без лишних полей (см. wish_transitions.py::
  // patch_wish_execution, WishExecutionPatch.subsidy_id).
  async function saveSubsidyId(val: number | null) {
    if (!editingWishId.value) return
    try {
      await apiFetch(`/wishes/${editingWishId.value}/execution`, {
        method: 'PATCH',
        body: JSON.stringify({ subsidy_id: val }),
      })
      if (editingWish.value) (editingWish.value as any).subsidy_id = val
      showSnack('Субсидия обновлена')
      await reloadApproverCandidates?.()
      await reloadActiveTab()
    } catch (e: any) {
      showSnack(`Ошибка: ${e?.payload?.message || e?.message || 'не удалось сохранить'}`, 'error')
    }
  }

  // Договор заявки (владелец, 12.10.2026, план lazy-swimming-hollerith.md,
  // п.2, правка 🟡): согласующий меняет «Договор (рамочный)» в том же месте
  // и тем же каналом, что «Мероприятие»/«Субсидия» выше (saveEventId/
  // saveSubsidyId) — точечный PATCH /execution, второй механизм не заводим.
  // Серверный гейт прав — тот же, что уже проверен в patch_wish_execution
  // (assignee/цепочка согласующих/менеджер+, см. wish_transitions.py).
  async function saveContractId(val: number | null) {
    if (!editingWishId.value) return
    try {
      await apiFetch(`/wishes/${editingWishId.value}/execution`, {
        method: 'PATCH',
        body: JSON.stringify({ contract_id: val }),
      })
      if (editingWish.value) (editingWish.value as any).contract_id = val
      showSnack('Договор заявки обновлён')
      await reloadActiveTab()
    } catch (e: any) {
      showSnack(`Ошибка: ${e?.payload?.message || e?.message || 'не удалось сохранить'}`, 'error')
    }
  }

  // Форма договора (владелец, пакет 2, 22.10.2026): согласующий меняет
  // «Форма договора» тем же точечным PATCH /execution, что и contract_id/
  // event_id/subsidy_id выше — второй механизм не заводим.
  async function saveContractForm(val: string | null) {
    if (!editingWishId.value) return
    try {
      await apiFetch(`/wishes/${editingWishId.value}/execution`, {
        method: 'PATCH',
        body: JSON.stringify({ contract_form: val }),
      })
      if (editingWish.value) (editingWish.value as any).contract_form = val
      wishForm.value.contract_form = val
      showSnack('Форма договора обновлена')
      await reloadActiveTab()
    } catch (e: any) {
      showSnack(`Ошибка: ${e?.payload?.message || e?.message || 'не удалось сохранить'}`, 'error')
    }
  }

  return {
    wishItemsFeoSnapshot, snapshotWishItemsFeo, wishItemsFeoDirtyList, wishItemsFeoDirty,
    feoAutosavePending, feoAutosaveSaving, feoAutosaveApplicable, wishFeoHeaderDirty,
    scheduleFeoAutosave, runFeoAutosave, flushFeoAutosave,
    savingExecution, saveExecution, saveAssignedTo, saveEventId, saveSubsidyId, saveContractId, saveContractForm,
  }
}

export type UseWishItemsFeoAutosaveReturn = ReturnType<typeof useWishItemsFeoAutosave>
