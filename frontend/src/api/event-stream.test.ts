import { describe, expect, it, vi } from 'vitest'
import { readEvents, type ServerEvent } from './event-stream.ts'

function streamOf(chunks: Uint8Array[]): ReadableStream<Uint8Array> {
  return new ReadableStream({
    pull(controller) {
      const chunk = chunks.shift()
      if (chunk) controller.enqueue(chunk)
      else controller.close()
    },
  })
}

async function readAll(body: ReadableStream<Uint8Array>): Promise<ServerEvent[]> {
  const events: ServerEvent[] = []
  for await (const event of readEvents(body)) events.push(event)
  return events
}

const bytes = (value: string) => new TextEncoder().encode(value)

describe('readEvents', () => {
  it('gives the same events wherever the network cuts the text', async () => {
    const all = bytes(
      'event: text\ndata: {"text":"Grüße 👋"}\n\n: comment\n\nevent: done\ndata: {}\n\n',
    )
    const expected = [
      { name: 'text', data: '{"text":"Grüße 👋"}' },
      { name: 'done', data: '{}' },
    ]
    for (let cut = 0; cut <= all.length; cut++) {
      expect(await readAll(streamOf([all.slice(0, cut), all.slice(cut)]))).toEqual(expected)
    }
    expect(await readAll(streamOf([...all].map((byte) => Uint8Array.of(byte))))).toEqual(expected)
  })

  it('accepts Windows line ends and data on several lines', async () => {
    expect(await readAll(streamOf([bytes('data: a\r\ndata: b\r\n\r\n')]))).toEqual([
      { name: 'message', data: 'a\nb' },
    ])
  })

  it('drops an event that was cut off', async () => {
    expect(await readAll(streamOf([bytes('data: a\n\ndata: b')]))).toEqual([
      { name: 'message', data: 'a' },
    ])
  })

  it('closes the connection when nobody reads any more', async () => {
    const onCancel = vi.fn()
    const body = new ReadableStream<Uint8Array>({
      start: (controller) => controller.enqueue(bytes('data: a\n\n')), // and it stays open
      cancel: onCancel,
    })
    for await (const event of readEvents(body)) {
      expect(event.data).toBe('a')
      break
    }
    expect(onCancel).toHaveBeenCalledOnce()
  })
})
