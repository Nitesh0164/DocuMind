import type { UserDocument } from '@/api/types'

/** What the icon of a document says. */
export const TYPE_LABELS: Record<UserDocument['type'], string> = {
  pdf: 'PDF',
  image: 'IMG',
  video: 'MP4',
}
