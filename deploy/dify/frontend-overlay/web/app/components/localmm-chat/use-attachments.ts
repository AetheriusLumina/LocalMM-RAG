'use client'

import type { ChatAttachment } from './attachment-contract'
import { useRef, useState } from 'react'
import { basePath } from '@/utils/var'
import {
  attachmentResponseSchema,
  IMAGE_COUNT_CAP,
  IMAGE_UPLOAD_CAP,
  imageFilenameSchema,
  imageMediaSchema,
} from './attachment-contract'

export function useAttachments() {
  const [items, setItems] = useState<ChatAttachment[]>([])
  const [lastSent, setLastSent] = useState<ChatAttachment[]>([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<'imageLimit' | 'imageUploadError' | null>(null)
  const uploadingRef = useRef(false)
  const add = async (files: File[]) => {
    if (uploadingRef.current || !files.length) return
    if (
      items.length + files.length > IMAGE_COUNT_CAP ||
      files.some(
        (file) =>
          file.size < 1 ||
          file.size > IMAGE_UPLOAD_CAP ||
          !imageFilenameSchema.safeParse(file.name).success ||
          !imageMediaSchema.safeParse(file.type).success,
      )
    ) {
      setError('imageLimit')
      return
    }
    uploadingRef.current = true
    setBusy(true)
    setError(null)
    try {
      for (const file of files) {
        const response = await fetch(
          `${basePath}/localmm/api/chat-attachments?filename=${encodeURIComponent(file.name)}`,
          {
            method: 'POST',
            credentials: 'same-origin',
            headers: { 'Content-Type': file.type },
            body: file,
          },
        )
        if (!response.ok) throw new Error('Image upload unavailable')
        const { attachment } = attachmentResponseSchema.parse(await response.json())
        setItems((old) => [...old, attachment])
      }
    } catch {
      setError('imageUploadError')
    } finally {
      uploadingRef.current = false
      setBusy(false)
    }
  }
  const clearSent = (ids: string[]) => {
    setLastSent(items.filter((item) => ids.includes(item.id)))
    setItems((old) => old.filter((item) => !ids.includes(item.id)))
  }
  const restoreLast = () => {
    setItems((old) =>
      [...old, ...lastSent.filter((item) => !old.some((current) => current.id === item.id))].slice(
        0,
        IMAGE_COUNT_CAP,
      ),
    )
    setLastSent([])
  }
  const reset = () => {
    setItems([])
    setLastSent([])
    setError(null)
  }
  return {
    items,
    ids: items.map((item) => item.id),
    busy,
    error,
    add,
    clearSent,
    restoreLast,
    lastSent,
    reset,
    remove: (id: string) => {
      setItems((old) => old.filter((item) => item.id !== id))
      setError(null)
    },
  }
}
export type AttachmentQueue = ReturnType<typeof useAttachments>
