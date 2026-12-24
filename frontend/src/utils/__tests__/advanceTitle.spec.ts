import { describe, expect, it } from 'vitest'
import { extractShortAdvanceNumber, formatAdvanceAmount, formatAdvanceTitle } from '../advanceTitle'

describe('advanceTitle', () => {
  it('extracts short advance number from registry/purchase numbers without duplicate №', () => {
    expect(extractShortAdvanceNumber('2026-ФАДМ-04970')).toBe('№04970')
    expect(extractShortAdvanceNumber('АВ-1861')).toBe('№1861')
    expect(extractShortAdvanceNumber('04970')).toBe('№04970')
    expect(extractShortAdvanceNumber('№04970')).toBe('№04970')
    expect(extractShortAdvanceNumber('№№1861')).toBe('№1861')
    expect(extractShortAdvanceNumber(1861)).toBe('№1861')
    expect(extractShortAdvanceNumber('б/н')).toBe('№б/н')
    expect(extractShortAdvanceNumber('№б/н')).toBe('№б/н')
    expect(extractShortAdvanceNumber(null, '', '  ', 'РЕЕ-2026-00999')).toBe('№00999')
    expect(extractShortAdvanceNumber(null, '', '   ')).toBe('')
  })

  it('formats full advance title in strict order: Subsidy -> Recipient -> Amount -> Subject -> Number', () => {
    const title = formatAdvanceTitle({
      subsidyName: 'ФАДМ 2026',
      recipientName: 'Иванов Иван Иванович',
      amount: 12559,
      subject: 'Канцтовары для офиса',
      number: '2026-ФАДМ-04970',
    })
    expect(title).toBe('ФАДМ 2026 — Иванов Иван Иванович — 12 559,00 ₽ — Канцтовары для офиса — №04970')

    const idxSub = title.indexOf('ФАДМ 2026')
    const idxRec = title.indexOf('Иванов Иван Иванович')
    const idxAmt = title.indexOf('12 559,00 ₽')
    const idxSubj = title.indexOf('Канцтовары для офиса')
    const idxNum = title.indexOf('№04970')
    expect(idxSub).toBeLessThan(idxRec)
    expect(idxRec).toBeLessThan(idxAmt)
    expect(idxAmt).toBeLessThan(idxSubj)
    expect(idxSubj).toBeLessThan(idxNum)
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

    expect(formatAdvanceTitle({ number: '2026-ФАДМ-04970' })).toBe('№04970')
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
        number: 'АВ-1861',
      }),
    ).toBe('ФАДМ — Сидоров С.С. — Расходники — №1861')
  })
})
