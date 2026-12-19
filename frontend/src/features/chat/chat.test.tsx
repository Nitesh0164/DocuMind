import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { logOut, startSession } from '@/api/session'
import type { ChatDone, ChatModel } from '@/api/types'
import {
  DEFAULT_MODEL,
  EXPERIMENTAL_MODEL,
  LOCAL_MODEL,
  openApp,
  tokensFor,
  workingBackend,
} from '@/test/app'
import { apiError, fakeApi, json, type FakeRequest } from '@/test/fakeApi'

const DONE: ChatDone = {
  session_id: 'session-1',
  message_id: 'message-1',
  refused: false,
  sources: [
    {
      number: 1,
      document_id: 'd1',
      chunk_id: 'c1',
      filename: 'handbook.pdf',
      type: 'pdf',
      page: 3,
      start_seconds: null,
      end_seconds: null,
    },
    {
      number: 2,
      document_id: 'd2',
      chunk_id: 'c2',
      filename: 'sign.png',
      type: 'image',
      page: null,
      start_seconds: null,
      end_seconds: null,
    },
  ],
  cost_usd: '0.00031200',
  cost_is_estimate: false,
}

/** An answer that the test sends piece by piece. */
function openAnswer() {
  let controller!: ReadableStreamDefaultController<Uint8Array>
  const body = new ReadableStream<Uint8Array>({ start: (given) => void (controller = given) })
  const send = (name: string, data: unknown) =>
    controller.enqueue(
      new TextEncoder().encode(`event: ${name}\ndata: ${JSON.stringify(data)}\n\n`),
    )
  return {
    response: new Response(body, { status: 200 }),
    write: (text: string) => send('text', { text }),
    finish: (changes: Partial<ChatDone> = {}) => {
      send('done', { ...DONE, ...changes })
      controller.close()
    },
    fail: (code: string, message: string) => {
      send('error', { code, message, request_id: 'request-1' })
      controller.close()
    },
    cut: () => controller.close(),
    break: () => controller.error(new TypeError('network error')),
  }
}

function answerWith(text: string, changes: Partial<ChatDone> = {}): Response {
  const answer = openAnswer()
  answer.write(text)
  answer.finish(changes)
  return answer.response
}

function backendWith(onChat: (request: FakeRequest) => Response | Promise<Response>) {
  return fakeApi((sent) => (sent.path === '/chat' ? onChat(sent) : workingBackend(sent)))
}

const chatsIn = (requests: FakeRequest[]) => requests.filter(({ path }) => path === '/chat')
const input = () => screen.findByRole('textbox', { name: 'Ask a question' })
const conversation = () => screen.getByRole('region', { name: 'Conversation' })
const COMPLETE = 'The answer is complete.'

beforeEach(() => startSession(tokensFor('anna')))

describe('an answer', () => {
  it('appears while it is written, and ends with sources, time and cost', async () => {
    const answer = openAnswer()
    const requests = backendWith(() => answer.response)
    const user = openApp('/')

    await user.type(await input(), '  How many days?  {Enter}')
    expect(await screen.findByText('Searching your documents…')).toBeVisible()
    expect(await input()).toHaveValue('')
    expect(chatsIn(requests)[0]?.body).toEqual({
      question: 'How many days?',
      session_id: null,
      model: 'default',
    })

    answer.write('You get **30')
    expect(await screen.findByText('You get **30')).toBeVisible()
    expect(screen.getByText('Writing…')).toBeVisible()

    answer.write(' days** [1].')
    answer.finish()
    await screen.findByText(COMPLETE)
    expect(screen.getByText('30 days').tagName).toBe('STRONG')
    expect(screen.getByText('$0.00031')).toBeVisible()
    expect(screen.getByText(/^\d+\.\d s$/)).toBeVisible()
    expect(screen.queryByText('Writing…')).not.toBeInTheDocument()
    expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('How many days?')
  })

  it('opens its source when a citation is clicked', async () => {
    backendWith(() => answerWith('See [1], [2] and [7].'))
    const user = openApp('/')
    await user.type(await input(), 'Why?{Enter}')
    await screen.findByText(COMPLETE)

    const inText = within(screen.getByText(/^See/))
    expect(inText.getByText('[7]').tagName).toBe('SPAN') // there is no source 7
    await user.click(inText.getByRole('button', { name: 'Source 2: sign.png' }))

    const panel = within(await screen.findByRole('dialog', { name: 'Sources & Citations' }))
    const [first, second] = panel.getAllByRole('listitem')
    expect(first).toHaveTextContent('1handbook.pdfPage 3')
    expect(first).not.toHaveAttribute('aria-current')
    expect(second).toHaveAttribute('aria-current', 'true')

    await user.click(panel.getByRole('button', { name: 'Close the sources' }))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('shows the preview of an image, loaded with the login', async () => {
    const createUrl = vi.fn(() => 'blob:preview')
    const revokeUrl = vi.fn()
    vi.stubGlobal(
      'URL',
      Object.assign(URL, { createObjectURL: createUrl, revokeObjectURL: revokeUrl }),
    )
    const requests = fakeApi((sent) => {
      if (sent.path === '/chat') return answerWith('See [1] and [2].')
      if (sent.path === '/documents/d2/thumbnail') return new Response('pixels')
      return workingBackend(sent)
    })
    const user = openApp('/')
    await user.type(await input(), 'Why?{Enter}')
    await user.click(await within(await screen.findByText(/^See/)).findByText('[2]'))

    const image = await screen.findByRole('img', { name: 'Preview of sign.png' })
    expect(image).toHaveAttribute('src', 'blob:preview')
    expect(createUrl).toHaveBeenCalledOnce()
    const previews = requests.filter(({ path }) => path.endsWith('/thumbnail'))
    expect(previews.map(({ path, token }) => [path, token])).toEqual([
      ['/documents/d2/thumbnail', 'anna'],
    ])

    await user.click(screen.getByRole('button', { name: 'Close the sources' }))
    expect(revokeUrl).toHaveBeenCalledExactlyOnceWith('blob:preview')
  })

  it('still shows the source if its preview is missing', async () => {
    fakeApi((sent) => {
      if (sent.path === '/chat') return answerWith('See [2].')
      if (sent.path.endsWith('/thumbnail')) return apiError(404, 'thumbnail_not_found')
      return workingBackend(sent)
    })
    const user = openApp('/')
    await user.type(await input(), 'Why?{Enter}')
    await user.click(await within(await screen.findByText(/^See/)).findByText('[2]'))

    const panel = within(await screen.findByRole('dialog', { name: 'Sources & Citations' }))
    await waitFor(() => expect(panel.getAllByRole('listitem')[1]).toHaveTextContent(/^2sign.png$/))
    expect(panel.queryByRole('img')).not.toBeInTheDocument()
  })

  describe('with a video as its source', () => {
    const VIDEO = {
      document_id: 'd2',
      chunk_id: 'c2',
      filename: 'film.mp4',
      type: 'video' as const,
      page: null,
    }
    const sources = [
      { ...VIDEO, number: 1, start_seconds: 30.2, end_seconds: 60.9 },
      { ...VIDEO, number: 2, start_seconds: 60.9, end_seconds: 92 },
    ]
    const play = vi.fn(() => Promise.resolve())
    const pause = vi.fn()

    beforeEach(() => {
      play.mockClear()
      pause.mockClear()
      // jsdom cannot play anything.
      vi.spyOn(HTMLMediaElement.prototype, 'play').mockImplementation(play)
      vi.spyOn(HTMLMediaElement.prototype, 'pause').mockImplementation(pause)
      vi.stubGlobal(
        'URL',
        Object.assign(URL, { createObjectURL: () => 'blob:film', revokeObjectURL: vi.fn() }),
      )
    })

    async function openSources(video: () => Response) {
      const requests = fakeApi((sent) => {
        if (sent.path === '/chat') return answerWith('First [1], then [2].', { sources })
        if (sent.path === '/documents/d2/video') return video()
        return workingBackend(sent)
      })
      const user = openApp('/')
      await user.type(await input(), 'Why?{Enter}')
      const citation = await within(await screen.findByText(/^First/)).findByText('[2]')
      expect(citation).toHaveAttribute('title', 'Source 2: film.mp4, 1:00–1:32')
      await user.click(citation)
      const loads = () => requests.filter(({ path }) => path.endsWith('/video'))
      return { user, loads }
    }

    it('plays it from the cited second, and loads it only then and only once', async () => {
      const { user, loads } = await openSources(() => new Response('film'))
      expect(loads()).toHaveLength(0)

      await user.click(screen.getByRole('button', { name: 'Play from 1:00' }))
      const second = await screen.findByLabelText<HTMLVideoElement>('Video film.mp4')
      fireEvent.loadedMetadata(second)
      expect(second.src).toBe('blob:film')
      expect(second.currentTime).toBe(60.9)
      expect(loads().map(({ token }) => token)).toEqual(['anna'])

      second.currentTime = 80
      await user.click(screen.getByRole('button', { name: 'Play from 1:00' }))
      expect(second.currentTime).toBe(60.9)
      expect(play).toHaveBeenCalledOnce()

      await user.click(screen.getByRole('button', { name: 'Play from 0:30' }))
      const players = await screen.findAllByLabelText('Video film.mp4')
      expect(loads()).toHaveLength(1)
      fireEvent.play(players[0] ?? second)
      expect(pause.mock.contexts).toEqual([second]) // not both at the same time
    })

    it('says what is wrong, and can be tried again', async () => {
      let isGone = true
      const { user } = await openSources(() =>
        isGone ? apiError(404, 'video_not_found', 'It is gone') : new Response('film'),
      )
      await user.click(screen.getByRole('button', { name: 'Play from 1:00' }))
      expect(await screen.findByText('It is gone')).toBeVisible()

      isGone = false
      await user.click(screen.getByRole('button', { name: 'Play from 1:00' }))
      const video = await screen.findByLabelText('Video film.mp4')
      expect(screen.queryByText('It is gone')).not.toBeInTheDocument()

      fireEvent.error(video)
      expect(await screen.findByText('Your browser cannot play this video.')).toBeVisible()
    })
  })

  it('can be copied together with its sources', async () => {
    backendWith(() => answerWith('30 days [1].'))
    const user = openApp('/')
    await user.type(await input(), 'Why?{Enter}')

    await user.click(await screen.findByRole('button', { name: 'Copy the answer' }))

    expect(await screen.findByText('Copied')).toBeVisible()
    expect(await navigator.clipboard.readText()).toBe(
      '30 days [1].\n\nSources:\n[1] handbook.pdf, page 3\n[2] sign.png',
    )
  })

  it('never becomes HTML, a link or an image', async () => {
    const attack =
      '<img src=x onerror=alert(1)> ![](https://evil.example/a) [link](javascript:alert(1))'
    backendWith(() => answerWith(attack, { sources: [] }))
    const user = openApp('/')
    await user.type(await input(), '<b>Why?</b>{Enter}')
    await screen.findByText(COMPLETE)

    expect(screen.getByText(attack)).toBeVisible()
    expect(conversation().querySelector('img, a, b, script, iframe')).toBeNull()
  })

  it('says it if the documents do not contain the answer', async () => {
    backendWith(() =>
      answerWith('I could not find this in your documents.', {
        refused: true,
        sources: [],
        cost_is_estimate: true,
      }),
    )
    const user = openApp('/')
    await user.type(await input(), 'Why?{Enter}')

    expect(await screen.findByText(/^Try other words/)).toBeVisible()
    expect(screen.getByText('≈ $0.00031')).toBeVisible()
    expect(screen.queryByRole('button', { name: 'Copy the answer' })).not.toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('says it if the server removed text that named no source', async () => {
    backendWith(() => answerWith('30 days [1]', { text_removed: true }))
    const user = openApp('/')
    await user.type(await input(), 'Why?{Enter}')

    expect(await screen.findByText(/^Part of this answer named no source/)).toBeVisible()
    expect(screen.getByText(/The answer may be incomplete\.$/)).toBeVisible()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument() // a note, not a problem
    expect(screen.getByRole('button', { name: 'Copy the answer' })).toBeVisible()
  })

  it.each([{ text_removed: false }, {}])(
    'says nothing about removed text otherwise',
    async (done) => {
      backendWith(() => answerWith('30 days [1].', done))
      const user = openApp('/')
      await user.type(await input(), 'Why?{Enter}')

      await screen.findByText(COMPLETE)
      expect(screen.queryByText(/named no source/)).not.toBeInTheDocument()
    },
  )

  it('marks an answer that came from the cache, and shows that it cost nothing', async () => {
    const done = { cached: true, cost_usd: '0', model: 'gpt-6-luna' }
    backendWith(() => answerWith('Yes [1].', done))
    const user = openApp('/')
    await user.type(await input(), 'Why?{Enter}')
    await screen.findByText(COMPLETE)

    expect(screen.getByText('Cached')).toBeVisible()
    expect(screen.getByText('$0')).toBeVisible()
    // It is a whole answer like any other: with its source and its model.
    expect(screen.getByRole('button', { name: 'Copy the answer' })).toBeVisible()
    expect(conversation()).toHaveTextContent('gpt-6-luna')
  })

  it.each([{ cached: false }, {}])(
    'does not mark an answer that a model wrote (%o)',
    async (changes) => {
      backendWith(() => answerWith('Yes [1].', changes))
      const user = openApp('/')
      await user.type(await input(), 'Why?{Enter}')
      await screen.findByText(COMPLETE)

      expect(screen.queryByText('Cached')).not.toBeInTheDocument()
      expect(screen.getByText('$0.00031')).toBeVisible()
    },
  )

  it('does not call an unknown cost free', async () => {
    backendWith(() => answerWith('Yes.', { cost_usd: null }))
    const user = openApp('/')
    await user.type(await input(), 'Why?{Enter}')
    expect(await screen.findByText('Cost not available')).toBeVisible()
  })
})

describe('the model', () => {
  /** A server on which the local model is switched on. */
  function backendWithLocal(
    onChat: (request: FakeRequest) => Response | Promise<Response>,
    local: ChatModel = LOCAL_MODEL,
  ) {
    return fakeApi((sent) => {
      if (sent.path === '/chat/models') return json(200, { items: [DEFAULT_MODEL, local] })
      return sent.path === '/chat' ? onChat(sent) : workingBackend(sent)
    })
  }
  const picker = () => screen.findByRole('combobox', { name: 'Model' })

  it('cannot be chosen if the server offers only one', async () => {
    const requests = backendWith(() => answerWith('Yes.', { model: 'gpt-6-luna' }))
    const user = openApp('/')

    await user.type(await input(), 'Why?{Enter}')

    await screen.findByText(COMPLETE)
    expect(screen.queryByRole('combobox')).not.toBeInTheDocument()
    expect(chatsIn(requests)[0]?.body).toMatchObject({ model: 'default' })
    expect(screen.getByText('gpt-6-luna')).toBeVisible() // who wrote the answer
  })

  it('is the default until the user chooses the local one, which the answer then names', async () => {
    const requests = backendWithLocal(() =>
      answerWith('Yes [1].', { model: LOCAL_MODEL.name, cost_usd: '0.00000200' }),
    )
    const user = openApp('/')

    expect(await picker()).toHaveValue('default')
    await user.selectOptions(await picker(), 'documind-qwen (on this server, free, slower)')
    await user.type(await input(), 'Why?{Enter}')

    await screen.findByText(COMPLETE)
    expect(chatsIn(requests)[0]?.body).toMatchObject({ model: 'local' })
    expect(within(conversation()).getByText('documind-qwen')).toBeVisible()
    expect(screen.getByText('$0.000002')).toBeVisible() // the search still costs a little
    expect(await picker()).toHaveValue('local') // stays for the next question
  })

  it('warns a developer who chooses an experimental one, and never chooses it by itself', async () => {
    const requests = backendWithLocal(
      () => answerWith('Yes [1].', { model: EXPERIMENTAL_MODEL.name }),
      EXPERIMENTAL_MODEL,
    )
    const user = openApp('/')
    const warning = /^Experimental, for developers: this model has not passed the quality check/

    expect(await picker()).toHaveValue('default')
    expect(screen.queryByText(warning)).not.toBeInTheDocument()
    await user.selectOptions(await picker(), 'documind-qwen (experimental)')

    expect(screen.getByText(warning)).toBeVisible()
    expect(await picker()).toHaveAccessibleDescription(warning)
    await user.type(await input(), 'Why?{Enter}')
    await screen.findByText(COMPLETE)
    expect(chatsIn(requests)[0]?.body).toMatchObject({ model: 'local' })

    await user.selectOptions(await picker(), 'default')
    expect(screen.queryByText(warning)).not.toBeInTheDocument()
  })

  it('never asks another model if the local one fails', async () => {
    const requests = backendWithLocal(() =>
      apiError(503, 'llm_unavailable', 'The local model is busy. Please try again in a moment.'),
    )
    const user = openApp('/')

    await user.selectOptions(await picker(), 'local')
    await user.type(await input(), 'Why?{Enter}')

    expect(await screen.findByRole('alert')).toHaveTextContent('The local model is busy.')
    expect(chatsIn(requests)).toHaveLength(1)
    expect(chatsIn(requests)[0]?.body).toMatchObject({ model: 'local' })
  })

  it('stays the default if the list of models cannot be read', async () => {
    const requests = fakeApi((sent) => {
      if (sent.path === '/chat/models') return apiError(404, 'not_found')
      return sent.path === '/chat' ? answerWith('Yes.') : workingBackend(sent)
    })
    const user = openApp('/')

    await user.type(await input(), 'Why?{Enter}')

    await screen.findByText(COMPLETE)
    expect(screen.queryByRole('combobox')).not.toBeInTheDocument()
    expect(chatsIn(requests)[0]?.body).toMatchObject({ model: 'default' })
  })
})

describe('problems', () => {
  it.each([
    [429, 'daily_limit_reached', 'You have reached your daily limit'],
    [429, 'too_many_requests', 'Too many requests'],
    [503, 'llm_unavailable', 'The AI service is not available'],
  ])('shows a refused question (%i %s), and asks it only once', async (status, code, message) => {
    const requests = backendWith(() => apiError(status, code, message))
    const user = openApp('/')

    await user.type(await input(), 'Why?{Enter}')

    expect(await screen.findByRole('alert')).toHaveTextContent(`${message}.`)
    expect(await input()).toHaveValue('Why?') // ready for another try, by hand
    expect(chatsIn(requests)).toHaveLength(1)
  })

  it('keeps the text of an answer that the server could not finish', async () => {
    const answer = openAnswer()
    const requests = backendWith(() => answer.response)
    const user = openApp('/')
    await user.type(await input(), 'Why?{Enter}')

    answer.write('Because')
    answer.fail('llm_unavailable', 'The AI service is not available')

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'The AI service is not available. The text above is incomplete and was not saved.',
    )
    expect(screen.getByText('Because')).toBeVisible()
    expect(chatsIn(requests)).toHaveLength(1)
  })

  it.each(['cut', 'break'] as const)(
    'does not take an answer for complete if the connection ends (%s)',
    async (how) => {
      const answer = openAnswer()
      const requests = backendWith(() => answer.response)
      const user = openApp('/')
      await user.type(await input(), 'Why?{Enter}')
      answer.write('Because')
      await screen.findByText('Because')

      answer[how]()

      expect(await screen.findByRole('alert')).toHaveTextContent(
        /connection was lost.*may have been saved and charged/,
      )
      expect(chatsIn(requests)).toHaveLength(1)
    },
  )

  it('repeats a question only if an old login was refused, before any work', async () => {
    let isOld = true
    const requests = fakeApi((sent) => {
      if (sent.path === '/auth/refresh') return json(200, tokensFor('anna'))
      if (sent.path !== '/chat') return workingBackend(sent)
      if (!isOld) return answerWith('Yes.')
      isOld = false
      return apiError(401, 'not_authenticated')
    })
    const user = openApp('/')
    await user.type(await input(), 'Why?{Enter}')

    expect(await screen.findByText(COMPLETE)).toBeInTheDocument()
    expect(chatsIn(requests)).toHaveLength(2)
  })
})

describe('the conversation', () => {
  it('can be stopped, and then goes on', async () => {
    const first = openAnswer()
    const second = openAnswer()
    const requests = backendWith(() =>
      chatsIn(requests).length === 1 ? first.response : second.response,
    )
    const user = openApp('/')
    await user.type(await input(), 'First?{Enter}')
    first.write('Because')
    await screen.findByText('Because')

    await user.click(screen.getByRole('button', { name: 'Stop the answer' }))

    expect(await screen.findByText(/^You stopped this answer/)).toBeVisible()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(await input()).toHaveValue('First?')

    await user.keyboard('{Enter}') // nothing: the focus is not in the input
    expect(chatsIn(requests)).toHaveLength(1)
    await user.clear(await input())
    await user.type(await input(), 'Second?{Enter}')
    second.write('Yes.')
    second.finish()
    expect(await screen.findByText(COMPLETE)).toBeInTheDocument()
    expect(within(conversation()).getAllByRole('listitem').length).toBeGreaterThanOrEqual(2)
  })

  it('sends one question at a time, and continues on other pages', async () => {
    const answer = openAnswer()
    const requests = backendWith(() => answer.response)
    const user = openApp('/')
    await user.type(await input(), 'First?{Enter}')
    await user.type(await input(), 'Next?{Enter}')
    await user.click(screen.getByRole('button', { name: 'New Chat' }))
    expect(chatsIn(requests)).toHaveLength(1)
    expect(await input()).toHaveValue('Next?')

    await user.click(screen.getByRole('link', { name: 'Documents' }))
    answer.write('Yes.')
    answer.finish()
    await user.click(screen.getByRole('link', { name: 'Chat' }))

    expect(await screen.findByText('Yes.')).toBeVisible()
    expect(await input()).toHaveValue('Next?')
  })

  it('belongs to one session until "New Chat"', async () => {
    const requests = backendWith(() => answerWith('Yes.'))
    const user = openApp('/')
    for (const question of ['One?', 'Two?']) {
      await user.type(await input(), `${question}{Enter}`)
      await waitFor(() =>
        expect(screen.getAllByText('Yes.')).toHaveLength(question === 'One?' ? 1 : 2),
      )
      await screen.findByText(COMPLETE)
    }

    await user.click(screen.getByRole('button', { name: 'New Chat' }))
    expect(screen.getByRole('heading', { level: 1, name: 'New Chat' })).toBeVisible()
    expect(await input()).toHaveFocus()
    await user.keyboard('Three?{Enter}')
    await screen.findByText(COMPLETE)

    expect(
      chatsIn(requests).map(({ body }) => (body as { session_id: unknown }).session_id),
    ).toEqual([null, 'session-1', null])
  })

  it('refuses empty and too long questions without asking the server', async () => {
    const requests = backendWith(() => answerWith('Yes.'))
    const user = openApp('/')
    await user.type(await input(), '   {Enter}')
    await user.clear(await input())
    await user.click(await input())
    await user.paste('👋'.repeat(2001))
    await user.keyboard('{Enter}')

    expect(await input()).toBeInvalid()
    expect(await input()).toHaveAccessibleDescription(
      'The question is too long: 2001 of 2000 characters.',
    )
    expect(chatsIn(requests)).toHaveLength(0)
  })

  it('is cancelled and forgotten after a logout', async () => {
    const answer = openAnswer()
    backendWith(() => answer.response)
    const errors = vi.spyOn(console, 'error')
    const user = openApp('/')
    await user.type(await input(), 'Secret?{Enter}')

    logOut()
    await screen.findByRole('heading', { name: 'Welcome back' })
    startSession(tokensFor('ben'))

    expect(await screen.findByRole('heading', { level: 1, name: 'New Chat' })).toBeVisible()
    expect(screen.queryByText('Secret?')).not.toBeInTheDocument()
    expect(errors).not.toHaveBeenCalled()
  })
})
