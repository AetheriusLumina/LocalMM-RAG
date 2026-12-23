'use client'

import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'

export function ComposerHint() {
  const { t } = useTranslation()
  const [visible, setVisible] = useState(true)
  useEffect(() => {
    // This timer owns informational copy only; actionable errors stay visible.
    const timer = window.setTimeout(() => setVisible(false), 5000)
    return () => window.clearTimeout(timer)
  }, [])
  return visible ? (
    <p role="status" className="px-3 pt-1 system-xs-regular text-text-accent">
      {t(($) => $['localmm.localHint'], { ns: 'share' })}
    </p>
  ) : null
}
