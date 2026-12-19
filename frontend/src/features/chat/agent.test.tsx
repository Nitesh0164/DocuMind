import { screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { startSession } from '@/api/session'
import type {
  AgentOffer,
  AnySource,
  ChatDone,
  ChatStep,
  SavedMessage,
  WebSource,
} from '@/api/types'
import {
  AGENT_WITH_WEB,
  DEFAULT_MODEL,
  LOCAL_MODEL,
  NO_AGENT,
  openApp,
  tokensFor,
  workingBackend,
} from '@/test/app'
import { apiError, fakeApi, json, type FakeRequest } from '@/test/fakeApi'

const PASSAGE: AnySource = {
  kind: 'passage',
  number: 1,
  document_id: 'd1',
  chunk_id: 'c1',
  filename: 'handbook.pdf',
  type: 'pdf',
  page: 3,
  start_seconds: null,
  end_seconds: null,
}
const SUMMARY: AnySource = {
  kind: 'summary',
  number: 2,
  document_id: 'd1',
  filename: 'handbook.pdf',
  type: 'pdf',
}
const WEB: WebSource = {
  kind: 'web',
  number: 3,
  url: 'https://example.org/cats?page=2',
  title: 'Cats and sleep',
}

const DONE: ChatDone = {
  session_id: 'session-1',
  message_id: 'message-1',
  refused: false,
  sources: [PASSAGE],
  cost_usd: '0.00410000',
  cost_is_estimate: false,
  model: 'gpt-6-luna',
  report: false,
}

const SEARCHED: ChatStep = {
  number: 1,
  tool: 'search_documents',
  ok: true,
  note: 'Found 2 passages in your documents.',
  sources: [1, 2],
}
const WEB_FAILED: ChatStep = {
  number: 2,
  tool: 'web_search',
  ok: false,
  note: 'The web search failed.',
  sources: [],
}

/** As the server writes it: a backslash in front of everything that Markdown could read. */
const REPORT = [
  '# Report',
  '',
  '**Question:** What do cats do \\<all day\\>?',
  '',
  '## Findings',
  '',
  '- Cats sleep 15 hours. [1]',
  '- They \\*\\*never\\*\\* read \\[9\\] or \\<b\\>bold\\</b\\> text. [1][3]',
  '',
  '## Not found in the sources',
  '',
  'No source that was read answers these points:',
  '',
  '- What they dream of \\<script\\>alert(1)\\</script\\> !\\[x\\]((link removed)',
  '',
  '## Sources',
  '',
  '- [1] handbook.pdf, page 3',
  '- [3] Web page: Cats and sleep <https://example.org/cats?page=2>',
  '',
  '## About this report',
  '',
  '- DocuMind wrote this report on 2026-12-19.',
  '',
].join('\n')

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
    step: (step: ChatStep) => send('step', step),
    write: (text: string) => send('text', { text }),
    finish: (changes: Partial<ChatDone> = {}) => {
      send('done', { ...DONE, ...changes })
      controller.close()
    },
    fail: (code: string, message: string) => {
      send('error', { code, message, request_id: 'request-1' })
      controller.close()
    },
  }
}

function answerWith(text: string, changes: Partial<ChatDone> = {}, steps: ChatStep[] = []) {
  const answer = openAnswer()
  steps.forEach(answer.step)
  answer.write(text)
  answer.finish(changes)
  return answer.response
}

type OnChat = (request: FakeRequest) => Response | Promise<Response>

/** A server that offers the agent, as `offer` says. */
function backendWith(onChat: OnChat, offer: AgentOffer | (() => AgentOffer) = AGENT_WITH_WEB) {
  return fakeApi((sent) => {
    if (sent.path === '/chat') return onChat(sent)
    if (sent.path === '/chat/agent') return json(200, typeof offer === 'function' ? offer() : offer)
    if (sent.path === '/chat/models') return json(200, { items: [DEFAULT_MODEL, LOCAL_MODEL] })
    return workingBackend(sent)
  })
}

function savedChat(answer: Partial<SavedMessage>) {
  const common = { created_at: '2026-01-05T10:00:00Z', refused: false, sources: [] }
  const messages: SavedMessage[] = [
    { ...common, id: 'q', role: 'user', content: 'What do cats do?' },
    { ...common, id: 'a', role: 'assistant', content: 'They sleep [1].', ...answer },
  ]
  const chat = { id: 'one', title: 'Cats', created_at: '', updated_at: '2026-01-05T10:00:00Z' }
  return fakeApi((sent) => {
    if (sent.path.startsWith('/chat/sessions/one')) {
      return json(200, { ...chat, messages, next_cursor: null })
    }
    return workingBackend(sent)
  })
}

const chatsIn = (requests: FakeRequest[]) => requests.filter(({ path }) => path === '/chat')
const input = () => screen.findByRole('textbox', { name: 'Ask a question' })
const conversation = () => screen.getByRole('region', { name: 'Conversation' })
const agentBox = () => screen.findByRole('checkbox', { name: /^Agent mode/ })
const webBox = () => screen.queryByRole('checkbox', { name: /web search/ })
const steps = () => within(screen.getByRole('region', { name: 'Steps of the agent' }))
/** A source under the answer. The same number can be a button in the text as well. */
const chip = async (name: RegExp) =>
  within(await screen.findByRole('list', { name: 'Sources of this answer' })).getByRole('button', {
    name,
  })
const COMPLETE = 'The answer is complete.'
const DOWNLOAD = 'Download report (.md)'

/** Opens the app, switches the agent on and sends a question. */
async function askTheAgent(question = 'Why?') {
  const user = openApp('/')
  await user.click(await agentBox())
  await user.type(await input(), `${question}{Enter}`)
  return user
}

beforeEach(() => startSession(tokensFor('anna')))

describe('agent mode', () => {
  it('is not offered if the server does not offer it', async () => {
    const requests = backendWith(() => answerWith('Yes.'), NO_AGENT)
    const user = openApp('/')

    await user.type(await input(), 'Why?{Enter}')
    await screen.findByText(COMPLETE)

    expect(screen.queryByRole('checkbox')).not.toBeInTheDocument()
    expect(screen.queryByRole('region', { name: 'Steps of the agent' })).not.toBeInTheDocument()
    // A normal question is sent exactly as before the agent existed.
    expect(chatsIn(requests)[0]?.body).toEqual({
      question: 'Why?',
      session_id: null,
      model: 'default',
    })
  })

  it('is off until the user switches it on, and the web search stays off', async () => {
    const requests = backendWith(() => answerWith('Yes.'))
    const user = openApp('/')

    expect(await agentBox()).not.toBeChecked()
    expect(webBox()).not.toBeInTheDocument() // only the agent can search the web
    await user.click(await agentBox())
    expect(webBox()).not.toBeChecked()
    expect(await input()).toHaveAccessibleDescription(/^The agent works in steps.*costs more/)
    await user.type(await input(), 'Why?{Enter}')
    await screen.findByText(COMPLETE)

    expect(chatsIn(requests)[0]?.body).toEqual({
      question: 'Why?',
      session_id: null,
      model: 'default',
      agent: true,
      web_search: false,
    })
    expect(await agentBox()).toBeChecked() // a mode: it stays until it is switched off
  })

  it('allows the web search for one question only', async () => {
    const requests = backendWith(() => answerWith('Yes.'))
    const user = openApp('/')
    await user.click(await agentBox())

    await user.click(webBox() as HTMLElement)
    expect(await input()).toHaveAccessibleDescription(
      /Only words from your question are sent to the web search/,
    )
    await user.type(await input(), 'One?{Enter}')
    await screen.findByText(COMPLETE)
    expect(webBox()).not.toBeChecked()
    await user.type(await input(), 'Two?{Enter}')
    await waitFor(() => expect(chatsIn(requests)).toHaveLength(2))

    expect(chatsIn(requests).map(({ body }) => body)).toMatchObject([
      { agent: true, web_search: true },
      { agent: true, web_search: false },
    ])
  })

  it('does not bring the web search back when it is switched off and on', async () => {
    const requests = backendWith(() => answerWith('Yes.'))
    const user = openApp('/')
    await user.click(await agentBox())
    await user.click(webBox() as HTMLElement)

    await user.click(await agentBox())
    expect(webBox()).not.toBeInTheDocument()
    await user.click(await agentBox())
    expect(webBox()).not.toBeChecked()
    await user.type(await input(), 'Why?{Enter}')

    await screen.findByText(COMPLETE)
    expect(chatsIn(requests)[0]?.body).toMatchObject({ agent: true, web_search: false })
  })

  it('never shows the web search if the server does not offer it', async () => {
    backendWith(() => answerWith('Yes.'), { ...AGENT_WITH_WEB, web_search: false })
    const user = openApp('/')

    await user.click(await agentBox())

    expect(await agentBox()).toBeChecked()
    expect(webBox()).not.toBeInTheDocument()
  })

  it('cannot be used with the local model, and never changes the model', async () => {
    const requests = backendWith(() => answerWith('Yes.'))
    const user = openApp('/')
    await user.click(await agentBox())
    await user.click(webBox() as HTMLElement)

    await user.selectOptions(screen.getByRole('combobox', { name: 'Model' }), 'local')
    expect(await agentBox()).toBeDisabled()
    expect(await agentBox()).not.toBeChecked()
    expect(screen.getByText(/works with the default model only/)).toBeVisible()
    expect(webBox()).not.toBeInTheDocument()
    await user.type(await input(), 'Why?{Enter}')
    await screen.findByText(COMPLETE)

    expect(chatsIn(requests)[0]?.body).toEqual({
      question: 'Why?',
      session_id: null,
      model: 'local',
    })
    // Going back to the default model does not switch anything on again.
    await user.selectOptions(screen.getByRole('combobox', { name: 'Model' }), 'default')
    expect(await agentBox()).toBeEnabled()
    expect(await agentBox()).not.toBeChecked()
  })
})

describe('the steps of the agent', () => {
  it('appear while it works, and stay with the answer', async () => {
    const answer = openAnswer()
    backendWith(() => answer.response)
    await askTheAgent()
    expect(
      await screen.findByText(/^The agent is working. This can take up to a minute/),
    ).toBeVisible()
    expect(screen.queryByText('Searching your documents…')).not.toBeInTheDocument()

    answer.step(SEARCHED)
    // Screen readers hear about each step when it arrives.
    expect(
      await screen.findByText('Step 1, Document search: Found 2 passages in your documents.'),
    ).toBeInTheDocument()
    expect(screen.getByText('The agent is working on the next step…')).toBeVisible()
    answer.step(WEB_FAILED)
    await screen.findByText('Step 2, Web search did not work: The web search failed.')

    answer.write('Cats sleep [1].')
    answer.finish()
    await screen.findByText(COMPLETE)
    const [first, second] = steps().getAllByRole('listitem')
    expect(first).toHaveTextContent('Document search: Found 2 passages in your documents.')
    expect(second).toHaveTextContent('Web search did not work: The web search failed.')
    expect(screen.getByText('Cats sleep', { exact: false })).toBeVisible()
    expect(screen.queryByText(/The agent is working/)).not.toBeInTheDocument()
  })

  it('show what the server says as text, and name tools that they do not know', async () => {
    const odd = { ...SEARCHED, tool: 'unknown', note: '<img src=x onerror=alert(1)> **done**' }
    backendWith(() => answerWith('Yes.', {}, [odd]))
    await askTheAgent()

    await screen.findByText(COMPLETE)
    expect(steps().getByRole('listitem')).toHaveTextContent(
      'Other tool: <img src=x onerror=alert(1)> **done**',
    )
    expect(conversation().querySelector('img, a, script, iframe')).toBeNull()
  })

  it('say it if the agent used no tools', async () => {
    backendWith(() => answerWith('Yes.'))
    await askTheAgent()

    await screen.findByText(COMPLETE)
    expect(steps().getByText('It used no tools.')).toBeVisible()
  })

  it('are there again after a reload', async () => {
    savedChat({ steps: [SEARCHED, WEB_FAILED], sources: [PASSAGE] })
    openApp('/chats/one')

    await screen.findByText('They sleep', { exact: false })
    const [first, second] = steps().getAllByRole('listitem')
    expect(first).toHaveTextContent('Document search: Found 2 passages in your documents.')
    expect(second).toHaveTextContent('Web search did not work: The web search failed.')
  })

  it.each([
    ['null', { steps: null }],
    ['missing', {}],
  ])('are not shown for a saved answer without the agent (%s)', async (_, answer) => {
    savedChat(answer)
    openApp('/chats/one')

    await screen.findByText('They sleep', { exact: false })
    expect(screen.queryByRole('region', { name: 'Steps of the agent' })).not.toBeInTheDocument()
  })
})

describe('an answer of the agent that lost text', () => {
  const REMOVED = /^Part of this answer named no source and was removed/

  it('says so when it arrives', async () => {
    backendWith(() => answerWith('Cats sleep [1]', { text_removed: true }, [SEARCHED]))
    await askTheAgent()

    await screen.findByText(COMPLETE)
    expect(screen.getByText(REMOVED)).toBeVisible()
    expect(steps().getByRole('listitem')).toHaveTextContent('Document search')
  })

  it.each([
    [true, 1],
    [false, 0],
    [undefined, 0],
  ])('says so again after a reload (%s)', async (text_removed, notes) => {
    savedChat({ steps: [SEARCHED], sources: [PASSAGE], text_removed })
    openApp('/chats/one')

    await screen.findByText('They sleep', { exact: false })
    expect(screen.queryAllByText(REMOVED)).toHaveLength(notes)
  })
})

describe('the sources of the agent', () => {
  it('say if they are a passage, a summary or a web page', async () => {
    backendWith(() => answerWith('See [1], [2] and [3].', { sources: [PASSAGE, SUMMARY, WEB] }))
    const user = await askTheAgent()
    await screen.findByText(COMPLETE)

    const chips = within(screen.getByRole('list', { name: 'Sources of this answer' }))
    const [passage, summary, web] = chips.getAllByRole('button')
    expect(passage).toHaveAccessibleName('Source 1: handbook.pdf, page 3')
    expect(passage).toHaveTextContent('1handbook.pdfp. 3')
    expect(summary).toHaveAccessibleName('Source 2: summary of handbook.pdf')
    expect(summary).toHaveTextContent('2handbook.pdfSummary')
    expect(web).toHaveAccessibleName('Source 3: web page Cats and sleep (example.org)')
    expect(web).toHaveTextContent('3Cats and sleepWeb')

    await user.click(web as HTMLElement)
    const panel = within(await screen.findByRole('dialog', { name: 'Sources & Citations' }))
    const cards = panel.getAllByRole('listitem')
    expect(cards[0]).toHaveTextContent('1handbook.pdfPage 3')
    expect(cards[1]).toHaveTextContent('2handbook.pdfSummary of this document')
    expect(cards[2]).toHaveTextContent('Cats and sleepWeb page · example.org')
    expect(cards[2]).toHaveTextContent('From the public web, not from your documents.')
    expect(cards[2]).toHaveAttribute('aria-current', 'true')
  })

  it('open a web page in a new tab that cannot reach back', async () => {
    backendWith(() => answerWith('See [3].', { sources: [WEB] }))
    const user = await askTheAgent()
    await user.click(await chip(/^Source 3/))

    const links = within(await screen.findByRole('dialog')).getAllByRole('link')
    expect(links).toHaveLength(1)
    expect(links[0]).toHaveAccessibleName('Open the page in a new tab')
    expect(links[0]).toHaveAttribute('href', 'https://example.org/cats?page=2')
    expect(links[0]).toHaveAttribute('target', '_blank')
    expect(links[0]).toHaveAttribute('rel', 'noopener noreferrer nofollow')
    expect(links[0]).toHaveAttribute('referrerpolicy', 'no-referrer')
  })

  it.each([
    'javascript:alert(1)',
    'data:text/html,<script>alert(1)</script>',
    'file:///etc/passwd',
    'https://bank.example@evil.example/login',
    'not an address',
  ])('never make a link of %s', async (url) => {
    const title = '<a href="https://evil.example">Click</a>'
    backendWith(() => answerWith('See [3].', { sources: [{ ...WEB, url, title }] }))
    const user = await askTheAgent()
    await user.click(await chip(/^Source 3/))

    const panel = await screen.findByRole('dialog')
    expect(within(panel).getByText(title)).toBeVisible() // the title is text, whatever it says
    expect(panel.querySelector('a')).toBeNull()
    // The page behind an open dialog is hidden from screen readers, so it is asked for as such.
    const behind = screen.getByRole('region', { name: 'Conversation', hidden: true })
    expect(behind.querySelector('a')).toBeNull()
  })
})

describe('a report', () => {
  const asReport = { report: true, sources: [PASSAGE, WEB] }

  it('is shown as text, with every protected character as itself', async () => {
    backendWith(() => answerWith(REPORT, asReport))
    await askTheAgent('What do cats do <all day>?')
    await screen.findByText(COMPLETE)

    const answer = within(conversation())
    expect(answer.getByText('Report')).toBeVisible()
    expect(answer.getByText('Question:').tagName).toBe('STRONG') // written by the server
    expect(answer.getByText('Question:').parentElement).toHaveTextContent(
      'Question: What do cats do <all day>?',
    )
    // What the model wrote stays text: no bold, no citation and no tag comes out of it.
    const finding = answer.getByText(/^They \*\*never\*\* read \[9\] or <b>bold<\/b> text\./)
    expect(
      within(finding)
        .getAllByRole('button')
        .map((chip) => chip.textContent),
    ).toEqual(['[1]', '[3]'])
    expect(
      answer.getByText('What they dream of <script>alert(1)</script> ![x]((link removed)'),
    ).toBeVisible()
    expect(answer.getByText(/Cats and sleep <https:\/\/example.org\/cats\?page=2>$/)).toBeVisible()
    expect(conversation().querySelector('img, a, b, script, iframe')).toBeNull()
    expect(conversation().querySelectorAll('strong')).toHaveLength(1)
  })

  it('stays text if a server sends it without protection', async () => {
    const attack = [
      '# Report',
      '',
      '- <img src=x onerror=alert(1)> [1]',
      '- [click](javascript:alert(1)) ![](https://evil.example/a?d=secret)',
      '- <https://evil.example> <script>alert(1)</script>',
    ].join('\n')
    backendWith(() => answerWith(attack, asReport))
    await askTheAgent()

    await screen.findByText(COMPLETE)
    expect(screen.getByText('<https://evil.example> <script>alert(1)</script>')).toBeVisible()
    expect(conversation().querySelector('img, a, script, iframe')).toBeNull()
  })

  it('can be saved as a Markdown file, which the browser builds by itself', async () => {
    const files: Blob[] = []
    const revokeUrl = vi.fn()
    const createUrl = (file: Blob) => `blob:report-${files.push(file)}`
    vi.stubGlobal(
      'URL',
      Object.assign(URL, { createObjectURL: createUrl, revokeObjectURL: revokeUrl }),
    )
    const clicked: { href: string; download: string }[] = []
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (
      this: HTMLAnchorElement,
    ) {
      clicked.push({ href: this.href, download: this.download })
    })
    const requests = backendWith(() => answerWith(REPORT, asReport))
    const user = await askTheAgent()
    const sentBefore = (await screen.findByText(COMPLETE)) && requests.length

    await user.click(screen.getByRole('button', { name: DOWNLOAD }))

    expect(clicked).toHaveLength(1)
    expect(clicked[0]?.href).toBe('blob:report-1')
    expect(clicked[0]?.download).toMatch(/^documind-report-\d{4}-\d{2}-\d{2}\.md$/)
    expect(files[0]?.type).toBe('text/markdown;charset=utf-8')
    expect(await files[0]?.text()).toBe(REPORT) // the file is what the server wrote
    expect(revokeUrl).toHaveBeenCalledExactlyOnceWith('blob:report-1')
    expect(requests).toHaveLength(sentBefore) // the server was not asked
    expect(conversation().querySelector('a')).toBeNull() // the link was never put on the page
  })

  it('is copied as it is, because it has its own list of sources', async () => {
    backendWith(() => answerWith(REPORT, asReport))
    const user = await askTheAgent()

    await user.click(await screen.findByRole('button', { name: 'Copy the answer' }))

    expect(await screen.findByText('Copied')).toBeVisible()
    expect(await navigator.clipboard.readText()).toBe(REPORT)
  })

  it('is a report again after a reload', async () => {
    const wrote: ChatStep = {
      number: 2,
      tool: 'generate_report',
      ok: true,
      note: 'x',
      sources: [1],
    }
    savedChat({ content: REPORT, report: true, steps: [SEARCHED, wrote], sources: [PASSAGE, WEB] })
    openApp('/chats/one')

    expect(await screen.findByRole('button', { name: DOWNLOAD })).toBeVisible()
    expect(screen.getByText(/^They \*\*never\*\* read \[9\]/)).toBeVisible()
    expect(steps().getAllByRole('listitem')[1]).toHaveTextContent('Report: x')
  })

  it.each([
    ['an answer of the agent', { steps: [SEARCHED], report: false }],
    ['a normal answer', {}],
  ])('is not made of %s, which keeps its backslashes', async (_, answer) => {
    savedChat({ content: 'Look in C:\\_files\\*.pdf \\[1\\] [1].', sources: [PASSAGE], ...answer })
    openApp('/chats/one')

    expect(await screen.findByText(/^Look in C:\\_files\\\*\.pdf \\\[1\\\]/)).toBeVisible()
    expect(screen.queryByRole('button', { name: DOWNLOAD })).not.toBeInTheDocument()
  })
})

describe('problems of the agent', () => {
  it('says that a normal question may still fit into the daily limit', async () => {
    const message =
      'Too little of your daily limit is left for the agent. It starts again at 00:00 UTC.'
    const requests = backendWith(() => apiError(429, 'agent_budget_too_low', message))
    await askTheAgent()

    expect(await screen.findByRole('alert')).toHaveTextContent(
      `${message} A question without agent mode costs less and may still be possible.`,
    )
    expect(await input()).toHaveValue('Why?') // ready for another try, by hand
    expect(chatsIn(requests)).toHaveLength(1)
    expect(await agentBox()).toBeChecked() // the user decides, not the page
  })

  it('keeps the steps of a run that took too long, and says that they were paid', async () => {
    const answer = openAnswer()
    const requests = backendWith(() => answer.response)
    await askTheAgent()
    answer.step(SEARCHED)
    await screen.findByText(/^Step 1/)

    answer.fail('agent_timeout', 'The agent took too long. Please try again.')

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'The agent took too long. Please try again. No answer was saved. The steps above still' +
        ' count towards your daily limit.',
    )
    expect(steps().getByRole('listitem')).toHaveTextContent('Document search')
    expect(screen.queryByText(/The agent is working/)).not.toBeInTheDocument()
    expect(await input()).toHaveValue('Why?')
    expect(chatsIn(requests)).toHaveLength(1) // never asked again by itself
  })

  it('can be stopped between two steps', async () => {
    const answer = openAnswer()
    const requests = backendWith(() => answer.response)
    const user = await askTheAgent()
    answer.step(SEARCHED)
    await screen.findByText(/^Step 1/)

    await user.click(screen.getByRole('button', { name: 'Stop the answer' }))

    expect(await screen.findByText(/^You stopped this answer/)).toBeVisible()
    expect(steps().getByRole('listitem')).toHaveTextContent('Document search')
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(screen.queryByText(/The agent is working/)).not.toBeInTheDocument()
    expect(chatsIn(requests)).toHaveLength(1)
  })

  it('takes the agent away if the server has switched it off in the meantime', async () => {
    let offer = AGENT_WITH_WEB
    const requests = backendWith(
      () => {
        offer = NO_AGENT
        return apiError(409, 'agent_not_available', 'The agent is not available. Ask without it.')
      },
      () => offer,
    )
    await askTheAgent()

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'The agent is not available. Ask without it.',
    )
    await waitFor(() => expect(screen.queryByRole('checkbox')).not.toBeInTheDocument())
    expect(chatsIn(requests)).toHaveLength(1) // and nobody answered in its place
  })
})
