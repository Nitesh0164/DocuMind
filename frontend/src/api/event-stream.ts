export interface ServerEvent {
  name: string
  data: string
}

function parseEvent(block: string): ServerEvent | null {
  let name = 'message'
  const data: string[] = []
  for (const line of block.split(/\r?\n/)) {
    if (line.startsWith('event:')) name = line.slice(6).trim()
    else if (line.startsWith('data:')) data.push(line.slice(5).replace(/^ /, ''))
    // Everything else is a comment or a field that we do not use.
  }
  return data.length > 0 ? { name, data: data.join('\n') } : null
}

/**
 * Reads Server-Sent Events. An empty line ends an event.
 *
 * The network cuts the text anywhere, also in the middle of a word or a character. So we keep
 * the rest until it is complete. An event without its end is dropped.
 */
export async function* readEvents(body: ReadableStream<Uint8Array>): AsyncGenerator<ServerEvent> {
  const reader = body.getReader()
  const decoder = new TextDecoder()
  let rest = ''
  try {
    for (;;) {
      const { done, value } = await reader.read()
      if (done) return
      rest += decoder.decode(value, { stream: true })
      const blocks = rest.split(/\r?\n\r?\n/)
      rest = blocks.pop() ?? ''
      for (const block of blocks) {
        const event = parseEvent(block)
        if (event) yield event
      }
    }
  } finally {
    // Nobody reads the rest, so the connection can be closed. It may be broken already.
    reader.cancel().catch(() => {})
  }
}
