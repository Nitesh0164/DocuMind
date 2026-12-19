import type { ChatStep } from '@/api/types'

// Our own names for the tools. The server sends "unknown" for anything else.
const TOOLS: Record<string, string> = {
  search_documents: 'Document search',
  summarize_document: 'Document summary',
  web_search: 'Web search',
  generate_report: 'Report',
}

export function getToolName(tool: string): string {
  return TOOLS[tool] ?? 'Other tool'
}

/** For screen readers, which tell about a step when it arrives. */
export function describeStep({ number, tool, ok, note }: ChatStep): string {
  return `Step ${number}, ${getToolName(tool)}${ok ? '' : ' did not work'}: ${note}`
}
