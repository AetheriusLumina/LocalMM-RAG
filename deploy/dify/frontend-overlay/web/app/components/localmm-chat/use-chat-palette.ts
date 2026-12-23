'use client'

import { createLocalStorageState } from 'foxact/create-local-storage-state'
import { useSyncExternalStore } from 'react'

export const palettes = ['mint', 'apricot', 'rain', 'pine', 'ocean', 'dusk'] as const
export type Palette = (typeof palettes)[number]
const [usePreference] = createLocalStorageState<string>('localmm.chat.appearance.v1', '', {
  raw: true,
})

function systemPalette(): Palette {
  const theme = document.documentElement.dataset.theme
  if (theme === 'dark' || theme === 'light') return theme === 'dark' ? 'ocean' : 'mint'
  return window.matchMedia?.('(prefers-color-scheme: dark)').matches ? 'ocean' : 'mint'
}

function subscribe(listener: () => void) {
  const media = window.matchMedia?.('(prefers-color-scheme: dark)')
  const appearance = new MutationObserver(listener)
  appearance.observe(document.documentElement, {
    attributes: true,
    attributeFilter: ['data-theme'],
  })
  media?.addEventListener('change', listener)
  return () => {
    media?.removeEventListener('change', listener)
    appearance.disconnect()
  }
}

export function useChatPalette() {
  const [saved, setPalette] = usePreference()
  const system = useSyncExternalStore(subscribe, systemPalette, (): Palette => 'mint')
  const palette = palettes.find((value) => value === saved) ?? system
  return { palette, setPalette }
}
