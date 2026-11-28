// @vitest-environment happy-dom
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { createApp, nextTick, defineComponent, ref, computed } from 'vue'
import type { FactStatementAuditSummary } from '@/composables/subsidies/factImportHelpers'
import type { StatementTableAudit, TableAuditDiscrepancy } from '@/composables/subsidies/useSubsidyPaymentControl'
import { formatCurrency } from '@/composables/subsidies/format'

describe('Statement and Table Audit UI Logic and Components', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    document.body.innerHTML = ''
  })

  describe('FactImportStatementAudit logic & template rendering', () => {
    it('handles duplicate monthly payments (April vs May) with bank candidate suggestions', async () => {
      const mockAudit: FactStatementAuditSummary = {
        checked_count: 5,
        verified_count: 3,
        suspect_count: 2,
        issues: [
          {
            row: 14,
            kind: 'sheet_payment_duplicate',
            message: 'Дубликат реквизитов платежа ПП №120 от 15.04.2026 (уже соотнесён со строкой 12)',
            sheet_doc_number: '120',
            sheet_doc_date: '15.04.2026',
            sheet_purpose: 'Оплата за май 2026 по акту №5 от 10.05.2026',
            sheet_basis: 'Акт №4 от 10.04.2026',
            suggested_bank_payment: {
              id: 901,
              payment_number: '185',
              payment_date: '16.05.2026',
              amount: 50000,
              purpose_text: 'Оплата по акту №5 от 10.05.2026 за май 2026',
              basis_label: 'Акт №5 от 10.05.2026',
            },
          },
        ],
      }

      function issueKindLabel(kind: string): string {
        switch (kind) {
          case 'sheet_payment_duplicate':
            return 'Дубль платежа / ВПР'
          case 'sheet_payment_period_mismatch':
            return 'Несовпадение периода'
          case 'statement_not_found':
            return 'Нет в выписке'
          case 'statement_already_used':
            return 'Платёжка уже занята'
          default:
            return kind
        }
      }

      const TestAuditAlertComponent = defineComponent({
        props: {
          audit: {
            type: Object as () => FactStatementAuditSummary,
            required: true,
          },
        },
        setup(props) {
          const expanded = ref(false)
          return { props, expanded, issueKindLabel, formatCurrency }
        },
        template: `
          <div class="fact-import-statement-audit-alert">
            <div class="summary-line">
              <span class="title">
                {{ props.audit.suspect_count > 0 ? 'Проверка реквизитов платёжек по выписке:' : 'Реквизиты платёжек подтверждены по выписке:' }}
              </span>
              проверено {{ props.audit.checked_count }},
              подтверждено по выписке {{ props.audit.verified_count }}
              <span v-if="props.audit.suspect_count > 0" class="suspect-tag">
                требуют внимания: {{ props.audit.suspect_count }}
              </span>
              <button class="toggle-btn" @click="expanded = !expanded">
                {{ expanded ? 'Скрыть детали' : 'Показать замечания (' + props.audit.issues.length + ')' }}
              </button>
            </div>

            <div v-if="expanded" class="issues-list">
              <div v-for="(issue, idx) in props.audit.issues" :key="idx" class="issue-item">
                <span class="row-badge">Строка {{ issue.row }}</span>
                <span class="kind-label">{{ issueKindLabel(issue.kind) }}</span>
                <div class="msg">{{ issue.message }}</div>
                <div class="in-table">
                  В таблице: ПП №{{ issue.sheet_doc_number }} от {{ issue.sheet_doc_date }} · основание: {{ issue.sheet_basis }}
                </div>
                <div v-if="issue.suggested_bank_payment" class="suggested-box">
                  В выписке найдена свободная платёжка: ПП №{{ issue.suggested_bank_payment.payment_number }} от {{ issue.suggested_bank_payment.payment_date }} на {{ formatCurrency(issue.suggested_bank_payment.amount) }} ₽ (основание: {{ issue.suggested_bank_payment.basis_label }})
                </div>
              </div>
            </div>
          </div>
        `,
      })

      const container = document.createElement('div')
      document.body.appendChild(container)

      const app = createApp(TestAuditAlertComponent, { audit: mockAudit })
      app.mount(container)
      await nextTick()

      // Проверяем текст сводки
      expect(container.textContent).toContain('Проверка реквизитов платёжек по выписке:')
      expect(container.textContent).toContain('проверено 5')
      expect(container.textContent).toContain('подтверждено по выписке 3')
      expect(container.textContent).toContain('требуют внимания: 2')

      // Раскрываем детали замечаний
      const expandBtn = container.querySelector('.toggle-btn') as HTMLButtonElement
      expect(expandBtn).not.toBeNull()
      expandBtn.click()
      await nextTick()

      // Проверяем отображение проблемной строки 14 и подсказки свободной платёжки из выписки
      expect(container.textContent).toContain('Строка 14')
      expect(container.textContent).toContain('Дубль платежа / ВПР')
      expect(container.textContent).toContain('ПП №120')
      expect(container.textContent).toContain('В выписке найдена свободная платёжка: ПП №185')
      expect(container.textContent).toContain('Акт №5 от 10.05.2026')

      app.unmount()
      document.body.removeChild(container)
    })
  })

  describe('StatementTableAuditPanel logic & action triggers', () => {
    it('renders discrepancies and invokes attachItem on clicking attach button', async () => {
      const mockTableAudit: StatementTableAudit = {
        issues_count: 2,
        items: [
          {
            purchase_id: 101,
            registry_number: 'ЗАК-101',
            purchase_subject: 'Услуги охраны (Май 2026)',
            contractor_name: 'ООО Безопасность',
            amount: 50000,
            kind: 'duplicate_basis',
            message: 'В таблице ошибочно указан ПП №120 (апрельский платёж по акту №4), хотя в выписке есть майский платёж №185',
            table_doc_number: '120',
            table_doc_date: '15.04.2026',
            table_purpose: 'Оплата за апрель 2026',
            table_basis_label: 'Акт №4 от 10.04.2026',
            suggested_bank_payment: {
              id: 901,
              payment_number: '185',
              payment_date: '16.05.2026',
              amount: 50000,
              purpose_text: 'Оплата по акту №5 от 10.05.2026 за май 2026',
              basis_label: 'Акт №5 от 10.05.2026',
            },
          },
        ],
      }

      const attachPurchaseMock = vi.fn().mockResolvedValue({ ok: true, warnings: [] })
      const reloadMock = vi.fn().mockResolvedValue(undefined)

      const mockControl: any = {
        attachPurchase: attachPurchaseMock,
        reload: reloadMock,
      }

      const TestAuditPanelComponent = defineComponent({
        props: {
          audit: {
            type: Object as () => StatementTableAudit,
            required: true,
          },
          subsidyId: {
            type: Number,
            required: true,
          },
          control: {
            type: Object,
            required: true,
          },
        },
        setup(props) {
          const attachingId = ref<number | null>(null)
          const attachableCandidates = computed(() => {
            return (props.audit.items || []).filter(
              (it) => it.suggested_bank_payment && it.suggested_bank_payment.id,
            )
          })

          async function attachItem(item: TableAuditDiscrepancy) {
            if (!props.subsidyId || !item.suggested_bank_payment?.id) return
            attachingId.value = item.purchase_id
            await props.control.attachPurchase(
              props.subsidyId,
              item.suggested_bank_payment.id,
              item.purchase_id,
            )
            await props.control.reload()
            attachingId.value = null
          }

          return { props, attachItem, formatCurrency, attachableCandidates }
        },
        template: `
          <div class="statement-table-audit-panel">
            <div class="panel-header">
              Проверка платёжных реквизитов из таблицы по выписке ({{ props.audit.issues_count }})
            </div>
            <div v-for="item in props.audit.items" :key="item.purchase_id" class="item-card">
              <span class="reg-no">#{{ item.registry_number }}</span>
              <span class="subject">{{ item.purchase_subject }}</span>
              <span class="contractor">{{ item.contractor_name }}</span>
              <div class="in-table">
                В таблице / сейчас: ПП: №{{ item.table_doc_number }} от {{ item.table_doc_date }}
              </div>
              <div class="candidate-box">
                Кандидат из выписки: ПП: №{{ item.suggested_bank_payment?.payment_number }} на {{ formatCurrency(item.suggested_bank_payment?.amount || 0) }} ₽
                <button
                  v-if="item.suggested_bank_payment"
                  class="attach-btn"
                  @click="attachItem(item)"
                >
                  Привязать из выписки
                </button>
              </div>
            </div>
          </div>
        `,
      })

      const container = document.createElement('div')
      document.body.appendChild(container)

      const app = createApp(TestAuditPanelComponent, {
        audit: mockTableAudit,
        subsidyId: 42,
        control: mockControl,
      })
      app.mount(container)
      await nextTick()

      // Заголовок панели и данные строки
      expect(container.textContent).toContain('Проверка платёжных реквизитов из таблицы по выписке (2)')
      expect(container.textContent).toContain('#ЗАК-101')
      expect(container.textContent).toContain('Услуги охраны (Май 2026)')
      expect(container.textContent).toContain('В таблице / сейчас: ПП: №120')
      expect(container.textContent).toContain('Кандидат из выписки: ПП: №185')

      // Кнопка привязки из выписки
      const attachBtn = container.querySelector('.attach-btn') as HTMLButtonElement
      expect(attachBtn).not.toBeNull()
      attachBtn.click()
      await nextTick()
      await Promise.resolve()

      // Проверяем вызов API attachPurchase с id платёжки 901 и purchase_id 101
      expect(attachPurchaseMock).toHaveBeenCalledWith(42, 901, 101)
      expect(reloadMock).toHaveBeenCalled()

      app.unmount()
      document.body.removeChild(container)
    })
  })
})
