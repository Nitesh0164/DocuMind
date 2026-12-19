import { describe, expect, it } from 'vitest'
import type { AnySource, WebSource } from '@/api/types'
import { getReportFilename } from './report.ts'
import { describeSource, getCopyText, getSourceName, getWebLink } from './sources.ts'

const web = (url: string, title = 'Cats'): WebSource => ({ kind: 'web', number: 3, url, title })

describe('getWebLink', () => {
  it.each(['https://example.org/a?b=1#c', 'http://example.org/'])('accepts %s', (url) => {
    expect(getWebLink(web(url))?.href).toBe(url)
  })

  it.each([
    'javascript:alert(1)',
    'JaVaScRiPt:alert(1)',
    ' javascript:alert(1)',
    'data:text/html,<script>alert(1)</script>',
    'vbscript:msgbox(1)',
    'file:///etc/passwd',
    'blob:https://example.org/1',
    '//example.org/a',
    '/chats/one',
    'https://bank.example@evil.example/',
    'https://user:secret@example.org/',
    'example.org',
    '',
  ])('refuses %s', (url) => {
    expect(getWebLink(web(url))).toBeNull()
  })
})

describe('a source in words', () => {
  const passage: AnySource = {
    number: 1, // no kind: saved before the agent existed
    document_id: 'd',
    chunk_id: 'c',
    filename: 'film.mp4',
    type: 'video',
    page: null,
    start_seconds: 30,
    end_seconds: 65,
  }
  const summary: AnySource = {
    kind: 'summary',
    number: 2,
    document_id: 'd',
    filename: 'handbook.pdf',
    type: 'pdf',
  }

  it('names its kind and its place', () => {
    expect(describeSource(passage)).toBe('Source 1: film.mp4, 0:30–1:05')
    expect(describeSource(summary)).toBe('Source 2: summary of handbook.pdf')
    expect(describeSource(web('https://example.org/a'))).toBe(
      'Source 3: web page Cats (example.org)',
    )
    expect(describeSource(web('javascript:alert(1)'))).toBe('Source 3: web page Cats')
  })

  it('uses the site as the name of a web page without a title', () => {
    expect(getSourceName(web('https://example.org/a', '  '))).toBe('example.org')
    expect(getSourceName(web('nothing', ''))).toBe('Web page')
  })

  it('is copied with the address of a web page, if that is a good one', () => {
    const sources = [passage, summary, web('https://example.org/a'), web('javascript:alert(1)')]
    expect(getCopyText('Yes [1].', sources)).toBe(
      'Yes [1].\n\nSources:\n[1] film.mp4, 0:30–1:05\n[2] summary of handbook.pdf\n' +
        '[3] web page Cats (https://example.org/a)\n[3] web page Cats',
    )
  })
})

describe('getReportFilename', () => {
  it('is made of the day, and of nothing that somebody wrote', () => {
    expect(getReportFilename(new Date(2026, 0, 5, 23, 59))).toBe('documind-report-2026-01-05.md')
    expect(getReportFilename(new Date(2026, 11, 19))).toBe('documind-report-2026-12-19.md')
  })
})
