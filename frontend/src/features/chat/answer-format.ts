// Turns the text of an answer into blocks. It knows only paragraphs, lists, bold text and
// citations. HTML, links and images stay plain text, so an answer can never load or run
// anything, whatever a document has told the model to write.

export type Inline =
  | { kind: 'text'; text: string; isBold: boolean }
  | { kind: 'citation'; number: number; isBold: boolean }

export type Block =
  | { kind: 'paragraph' | 'heading'; content: Inline[] }
  | { kind: 'list'; items: { label: string | null; content: Inline[] }[] }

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

function parseInline(text: string): Inline[] {
  return text
    .split(/\*\*([^*]+)\*\*/)
    .flatMap((part, index) => parseCitations(part, index % 2 === 1))
}

export function parseAnswer(answer: string): Block[] {
  const blocks: Block[] = []
  let paragraph: string[] = []

  function endParagraph(): void {
    if (paragraph.length > 0) {
      blocks.push({ kind: 'paragraph', content: parseInline(paragraph.join('\n')) })
    }
    paragraph = []
  }

  for (const line of answer.split(/\r?\n/)) {
    const heading = /^\s*#{1,6}\s+(.+)$/.exec(line)
    const item = /^\s*(?:[-*•]|(\d{1,3})[.)])\s+(.+)$/.exec(line)
    if (heading?.[1]) {
      endParagraph()
      blocks.push({ kind: 'heading', content: parseInline(heading[1]) })
    } else if (item?.[2]) {
      endParagraph()
      const last = blocks.at(-1)
      const entry = { label: item[1] ?? null, content: parseInline(item[2]) }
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
