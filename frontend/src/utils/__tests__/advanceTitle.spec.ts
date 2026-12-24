import { describe, expect, it } from 'vitest'
import { formatAdvanceAmount, formatAdvanceTitle } from '../advanceTitle'

describe('advanceTitle', () => {
  it('formats full advance title in strict order: Subsidy -> Recipient -> Amount -> Subject', () => {
    const title = formatAdvanceTitle({
      subsidyName: 'ФАДМ 2026',
      recipientName: 'Иванов Иван Иванович',
      amount: 12559,
      subject: 'Канцтовары для офиса',
    })
    expect(title).toBe('ФАДМ 2026 — Иванов Иван Иванович — 12 559,00 ₽ — Канцтовары для офиса')

    const idxSub = title.indexOf('ФАДМ 2026')
    const idxRec = title.indexOf('Иванов Иван Иванович')
    const idxAmt = title.indexOf('12 559,00 ₽')
    const idxSubj = title.indexOf('Канцтовары для офиса')
    expect(idxSub).toBeLessThan(idxRec)
    expect(idxRec).toBeLessThan(idxAmt)
    expect(idxAmt).toBeLessThan(idxSubj)
  })

  it('skips empty, null, undefined and whitespace-only parts without dangling separators', () => {
    expect(
      formatAdvanceTitle({
        subsidyName: null,
        recipientName: '  Петров П.П.  ',
        amount: 500.5,
        subject: '   ',
      }),
    ).toBe('Петров П.П. — 500,50 ₽')

    expect(
      formatAdvanceTitle({
        subsidyName: 'Субсидия А',
        recipientName: undefined,
        amount: null,
        subject: 'Доставка',
      }),
    ).toBe('Субсидия А — Доставка')

    expect(formatAdvanceTitle({})).toBe('')
  })

  it('formats decimal/string amounts and omits zero or negative amounts', () => {
    expect(formatAdvanceAmount(12559)).toBe('12 559,00 ₽')
    expect(formatAdvanceAmount('1000.5')).toBe('1 000,50 ₽')
    expect(formatAdvanceAmount('2 500,25')).toBe('2 500,25 ₽')
    expect(formatAdvanceAmount(0)).toBe('')
    expect(formatAdvanceAmount(-100)).toBe('')
    expect(formatAdvanceAmount(null)).toBe('')

    expect(
      formatAdvanceTitle({
        subsidyName: 'ФАДМ',
        recipientName: 'Сидоров С.С.',
        amount: 0,
        subject: 'Расходники',
      }),
    ).toBe('ФАДМ — Сидоров С.С. — Расходники')
  })
})
