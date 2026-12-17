import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState, type ReactNode } from 'react'
import { ApiError } from '@/api/client'
import { uploadDocument } from '@/api/documents'
import type { UserDocument } from '@/api/types'
import { ACCEPTED_FILES, checkFile } from './file-check.ts'
import { UploadContext, type Upload } from './upload-context.ts'
import { DOCUMENTS_KEY } from './useDocuments.ts'
import { useFileDrop } from './useFileDrop.ts'

interface Job {
  id: number
  file: File
}

function explain(error: unknown): string {
  // We have checked the name, so the content is something else. Videos come with Phase 6.2,
  // but the message of the server names them already.
  if (error instanceof ApiError && error.code === 'unsupported_file_type') {
    return 'This is not a real PDF, PNG or JPG file.'
  }
  return error instanceof Error ? error.message : 'The upload did not work.'
}

/** Uploads files one after the other, also while the user looks at another page. */
export function UploadProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient()
  const [uploads, setUploads] = useState<Upload[]>([])
  const [announcement, setAnnouncement] = useState('')
  const picker = useRef<HTMLInputElement>(null)
  const nextId = useRef(1)
  const waiting = useRef<Job[]>([])
  const isWorking = useRef(false)

  // After a logout, the next file must not go into the account of the next user.
  const life = useRef(new AbortController())
  useEffect(() => {
    const controller = new AbortController()
    life.current = controller
    return () => controller.abort()
  }, [])

  function change(id: number, changes: Partial<Upload>): void {
    setUploads((all) => all.map((one) => (one.id === id ? { ...one, ...changes } : one)))
  }

  function dismiss(id: number): void {
    setUploads((all) => all.filter((one) => one.id !== id))
  }

  async function upload({ id, file }: Job, signal: AbortSignal): Promise<void> {
    change(id, { status: 'uploading' })
    try {
      const { document, isNew } = await uploadDocument(file, signal)
      if (signal.aborted) return
      if (isNew) {
        // Show it at once, and do not wait until the list is loaded again.
        queryClient.setQueryData<UserDocument[]>(DOCUMENTS_KEY, (all) => all && [document, ...all])
        dismiss(id)
        setAnnouncement(`${file.name} was uploaded.`)
      } else {
        const message = `You already have this file, as “${document.filename}”.`
        change(id, { status: 'duplicate', message })
        setAnnouncement(message)
      }
    } catch (error) {
      if (signal.aborted) return
      const message = explain(error)
      change(id, { status: 'failed', message })
      setAnnouncement(`${file.name} was not uploaded. ${message}`)
    }
    void queryClient.invalidateQueries({ queryKey: DOCUMENTS_KEY })
  }

  async function work(): Promise<void> {
    if (isWorking.current) return
    isWorking.current = true
    const { signal } = life.current
    for (let job = waiting.current.shift(); job; job = waiting.current.shift()) {
      await upload(job, signal)
      if (signal.aborted) return
    }
    isWorking.current = false
  }

  function addFiles(files: File[]): void {
    const added = files.map((file) => ({ id: nextId.current++, file, problem: checkFile(file) }))
    setUploads((all) => [
      ...all,
      ...added.map(({ id, file, problem }): Upload => ({
        id,
        filename: file.name,
        status: problem ? 'failed' : 'waiting',
        message: problem ?? undefined,
      })),
    ])
    const refused = added.filter(({ problem }) => problem)
    if (refused.length > 0) {
      setAnnouncement(refused.map(({ file, problem }) => `${file.name}: ${problem}`).join(' '))
    }
    waiting.current.push(...added.filter(({ problem }) => !problem))
    void work()
  }

  const isDraggingFiles = useFileDrop(addFiles)

  return (
    <UploadContext.Provider
      value={{
        uploads,
        announcement,
        isDraggingFiles,
        openFilePicker: () => picker.current?.click(),
        dismiss,
      }}
    >
      {children}
      <input
        ref={picker}
        type="file"
        accept={ACCEPTED_FILES}
        multiple
        hidden
        data-testid="file-picker"
        onChange={(event) => {
          addFiles([...(event.target.files ?? [])])
          event.target.value = '' // so that the same file can be chosen again
        }}
      />
    </UploadContext.Provider>
  )
}
