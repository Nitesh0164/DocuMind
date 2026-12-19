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

  it('keeps the backslashes of an answer that is no report', () => {
    expect(parseAnswer('In C:\\\\new\\_files \\[1\\]')).toEqual([
      { kind: 'paragraph', content: [text('In C:\\\\new\\_files \\[1\\]')] },
    ])
  })
})

describe('parseAnswer of a report', () => {
  const report = (line: string) => parseAnswer(line, true)

  it('shows every protected character as itself', () => {
    expect(report('\\\\ \\` \\* \\_ \\[ \\] \\< \\> \\# \\~')).toEqual([
      { kind: 'paragraph', content: [text('\\ ` * _ [ ] < > # ~')] },
    ])
  })

  it.each([
    ['\\[1\\]', '[1]'],
    ['\\*\\*bold\\*\\*', '**bold**'],
    ['\\<img src=x onerror=alert(1)\\>', '<img src=x onerror=alert(1)>'],
    ['!\\[x\\]((link removed)', '![x]((link removed)'],
    ['\\# no heading', '# no heading'],
    ['a \\\\[1\\] b', 'a \\[1] b'],
  ])('makes plain text of %s', (line, shown) => {
    expect(report(line)).toEqual([{ kind: 'paragraph', content: [text(shown)] }])
  })

  it('still finds what the server wrote: headings, lists, bold text and citations', () => {
    expect(report('## Findings\n\n- Cats \\[sleep\\]. [1][3]\n\n**Question:** Why\\?')).toEqual([
      { kind: 'heading', content: [text('Findings')] },
      {
        kind: 'list',
        items: [{ label: null, content: [text('Cats [sleep]. '), citation(1), citation(3)] }],
      },
      { kind: 'paragraph', content: [text('Question:', true), text(' Why\\?')] },
    ])
  })

  it('leaves a backslash in front of other characters alone', () => {
    expect(report('C:\\new \\!')).toEqual([
      { kind: 'paragraph', content: [text('C:\\new \\!')] },
    ])
  })
})
