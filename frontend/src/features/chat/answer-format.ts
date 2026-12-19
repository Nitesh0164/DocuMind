// Turns the text of an answer into blocks. It knows only paragraphs, lists, bold text and
// citations. HTML, links and images stay plain text, so an answer can never load or run
// anything, whatever a document has told the model to write.
//
// A report is Markdown that the server wrote: see report_tool.py in the backend. It uses
// only what this file knows, plus a backslash in front of every character that could mean
// something in Markdown. So this file can show a report too, and no Markdown library is
// needed. Such a library would have to be told to leave out HTML, links and images. Here
// they cannot happen.

export type Inline =
  | { kind: 'text'; text: string; isBold: boolean }
  | { kind: 'citation'; number: number; isBold: boolean }

export type Block =
  | { kind: 'paragraph' | 'heading'; content: Inline[] }
  | { kind: 'list'; items: { label: string | null; content: Inline[] }[] }

// A backslash and the character that it protects. The same characters as in plain() of
// the backend. "\<" means: show "<", and do nothing else with it.
const ESCAPED = /\\([\\`*_[\]<>#~])/

function parseCitations(text: string, isBold: boolean): Inline[] {
  // With a group in the pattern, split() returns the groups too, at every second place.
  return text
    .split(/\[(\d{1,3})\]/)
    .map((part, index): Inline =>
      index % 2 === 1
        ? { kind: 'citation', number: Number(part), isBold }
        : { kind: 'text', text: part, isBold },
    )
    .filter((part) => part.kind === 'citation' || part.text !== '')
}

function parseMarks(text: string): Inline[] {
  return text
    .split(/\*\*([^*]+)\*\*/)
    .flatMap((part, index) => parseCitations(part, index % 2 === 1))
}

/** Makes one piece of text out of pieces that follow each other. */
function joinTexts(parts: Inline[]): Inline[] {
  const joined: Inline[] = []
  for (const part of parts) {
    const last = joined.at(-1)
    if (part.kind === 'text' && last?.kind === 'text' && last.isBold === part.isBold) {
      joined[joined.length - 1] = { ...last, text: last.text + part.text }
    } else {
      joined.push(part)
    }
  }
  return joined
}

function parseInline(text: string, isReport: boolean): Inline[] {
  if (!isReport) return parseMarks(text)
  // The protected characters are taken out first, at every second place. So "\[1\]" can
  // never become a citation, and "\*\*" never bold text: they are only looked for in the
  // rest. An answer that is no report keeps its backslashes, such as in "C:\files".
  const parts = text
    .split(ESCAPED)
    .flatMap((part, index): Inline[] =>
      index % 2 === 1 ? [{ kind: 'text', text: part, isBold: false }] : parseMarks(part),
    )
  return joinTexts(parts)
}

/** `isReport`: the text is a report from the server, with its backslashes. */
export function parseAnswer(answer: string, isReport = false): Block[] {
  const blocks: Block[] = []
  let paragraph: string[] = []

  function endParagraph(): void {
    if (paragraph.length > 0) {
      blocks.push({
        kind: 'paragraph',
        content: parseInline(paragraph.join('\n'), isReport),
      })
    }
    paragraph = []
  }

  for (const line of answer.split(/\r?\n/)) {
    const heading = /^\s*#{1,6}\s+(.+)$/.exec(line)
    const item = /^\s*(?:[-*•]|(\d{1,3})[.)])\s+(.+)$/.exec(line)
    if (heading?.[1]) {
      endParagraph()
      blocks.push({
        kind: 'heading',
        content: parseInline(heading[1], isReport),
      })
    } else if (item?.[2]) {
      endParagraph()
      const last = blocks.at(-1)
      const entry = {
        label: item[1] ?? null,
        content: parseInline(item[2], isReport),
      }
      if (last?.kind === 'list') last.items.push(entry)
      else blocks.push({ kind: 'list', items: [entry] })
    } else if (line.trim() === '') {
      endParagraph()
    } else {
      paragraph.push(line.trim())
    }
  }
  endParagraph()
  return blocks
}
