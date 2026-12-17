import { describe, expect, it } from 'vitest'
import { parseAnswer } from './answer-format.ts'

const text = (value: string, isBold = false) => ({ kind: 'text', text: value, isBold })
const citation = (number: number) => ({ kind: 'citation', number, isBold: false })

describe('parseAnswer', () => {
  it('finds paragraphs, lists, bold text and citations', () => {
    expect(parseAnswer('You get **30 days** [1].\n\n1. Ask [2][3]\n2) Wait\n\nGood luck')).toEqual([
      {
        kind: 'paragraph',
        content: [text('You get '), text('30 days', true), text(' '), citation(1), text('.')],
      },
      {
        kind: 'list',
        items: [
          { label: '1', content: [text('Ask '), citation(2), citation(3)] },
          { label: '2', content: [text('Wait')] },
        ],
      },
      { kind: 'paragraph', content: [text('Good luck')] },
    ])
  })

  it('reads bullets and headings, also without empty lines between them', () => {
    expect(parseAnswer('## Rules\nThey are:\n- one\n* two').map(({ kind }) => kind)).toEqual([
      'heading',
      'paragraph',
      'list',
    ])
  })

  it.each([
    '<img src=x onerror=alert(1)>',
    '[click](https://evil.example)',
    '![](https://evil.example/?q=secret)',
    'half **bold',
    '[1',
    '[1234]',
    'in 2024. Then',
  ])('leaves %s as plain text', (answer) => {
    expect(parseAnswer(answer)).toEqual([{ kind: 'paragraph', content: [text(answer)] }])
  })
})
