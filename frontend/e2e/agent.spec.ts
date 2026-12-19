import { readFile } from 'node:fs/promises'
import { expect, test, type Page } from '@playwright/test'
import { fakeBackend, getOverflow, openLoggedIn } from './backend.ts'

// As the server writes a report: see report_tool.py in the backend.
const REPORT = `# Report

**Question:** What does the handbook say about a stolen laptop?

## Findings

- A stolen laptop must be reported to the company within 24 hours. [1]
- The police report is due within 48 hours, with the number sent to \\<IT\\>. [1][2]

## Not found in the sources

No source that was read answers these points:

- Who pays for the new laptop \\<script\\>alert(1)\\</script\\>

## Sources

- [1] Employee Handbook.pdf, page 18
- [2] Web page: Reporting theft <https://example.org/theft?step=1>

## About this report

- DocuMind wrote this report on 2026-12-19. For this question it read 4 sources, and the report cites 2 of them.
`

const STEPS = [
  { number: 1, tool: 'search_documents', ok: true, note: 'Found 3 passages in your documents.' },
  { number: 2, tool: 'web_search', ok: true, note: 'Searched the web. Read 1 results.' },
  {
    number: 3,
    tool: 'summarize_document',
    ok: false,
    note: 'There was no room left for a summary.',
  },
  {
    number: 4,
    tool: 'generate_report',
    ok: true,
    note: 'Wrote a report with 2 findings from 2 sources.',
  },
]

const SOURCES = [
  {
    kind: 'passage',
    number: 1,
    document_id: 'd',
    chunk_id: 'c',
    filename: 'Employee Handbook.pdf',
    type: 'pdf',
    page: 18,
    start_seconds: null,
    end_seconds: null,
  },
  { kind: 'web', number: 2, url: 'https://example.org/theft?step=1', title: 'Reporting theft' },
]

/** A server that offers the agent and the web search, and answers with a report. */
async function agentBackend(page: Page): Promise<void> {
  await fakeBackend(page)
  await page.route('**/api/v1/chat/agent', (route) =>
    route.fulfill({ json: { available: true, web_search: true, model: 'gpt-6-luna' } }),
  )
  const done = {
    session_id: 's',
    message_id: 'm',
    refused: false,
    sources: SOURCES,
    cost_usd: '0.00410000',
    cost_is_estimate: false,
    model: 'gpt-6-luna',
    report: true,
  }
  const events = [
    ...STEPS.map((step) => ['step', { ...step, sources: [] }] as const),
    ['text', { text: REPORT }] as const,
    ['done', done] as const,
  ]
  const body = events
    .map(([name, data]) => `event: ${name}\ndata: ${JSON.stringify(data)}\n\n`)
    .join('')
  await page.route('**/api/v1/chat', (route) =>
    route.fulfill({ contentType: 'text/event-stream', body }),
  )
}

async function askForAReport(page: Page): Promise<void> {
  await page.getByRole('checkbox', { name: 'Agent mode' }).check()
  await page.getByRole('textbox', { name: 'Ask a question' }).fill('Write a report, please')
  await page.keyboard.press('Enter')
  await expect(page.getByText('The answer is complete.')).toBeAttached()
}

test('a report of the agent is saved as the file that the server wrote', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await agentBackend(page)
  await openLoggedIn(page, '/')
  await expect(page.getByRole('checkbox', { name: /web search/ })).toHaveCount(0)
  await askForAReport(page)

  const steps = page.getByRole('region', { name: 'Steps of the agent' }).getByRole('listitem')
  await expect(steps).toHaveCount(4)
  await expect(
    page.getByText('Who pays for the new laptop <script>alert(1)</script>'),
  ).toBeVisible()

  const [download] = await Promise.all([
    page.waitForEvent('download'),
    page.getByRole('button', { name: 'Download report (.md)' }).click(),
  ])
  expect(download.suggestedFilename()).toMatch(/^documind-report-\d{4}-\d{2}-\d{2}\.md$/)
  expect(await readFile(await download.path(), 'utf8')).toBe(REPORT)

  // The only link to another website is the one in the list of sources.
  const panel = page.getByRole('complementary', { name: 'Sources & Citations' })
  const link = panel.getByRole('link')
  await expect(link).toHaveCount(1)
  await expect(link).toHaveAttribute('href', 'https://example.org/theft?step=1')
  await expect(link).toHaveAttribute('rel', 'noopener noreferrer nofollow')
  await expect(page.getByRole('region', { name: 'Conversation' }).getByRole('link')).toHaveCount(0)
})

test('the agent fits on a phone', async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 640 })
  await agentBackend(page)
  await openLoggedIn(page, '/')
  await page.getByRole('checkbox', { name: 'Agent mode' }).check()
  await page.getByRole('checkbox', { name: /web search/ }).check()
  expect(await getOverflow(page)).toBe(0)

  await askForAReport(page)

  await expect(page.getByRole('checkbox', { name: /web search/ })).not.toBeChecked()
  expect(await getOverflow(page)).toBe(0)
})
