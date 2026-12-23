'use client'

import type { Palette } from './use-chat-palette'
import { Popover, PopoverContent, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { useId } from 'react'
import { useTranslation } from 'react-i18next'
import { palettes } from './use-chat-palette'
import styles from './workspace.module.css'

export function AppearancePicker({
  palette,
  onChange,
}: {
  palette: Palette
  onChange: (value: Palette) => void
}) {
  const { t } = useTranslation()
  const groupId = useId()
  const title = t(($) => $['localmm.appearance'], { ns: 'share' })
  return (
    <Popover>
      <PopoverTrigger
        render={
          <button
            type="button"
            className={styles.appearanceButton}
            aria-label={title}
            title={title}
          />
        }
      >
        <i className="i-ri-palette-line size-[17px]" aria-hidden="true" />
        <span>{title}</span>
      </PopoverTrigger>
      <PopoverContent placement="bottom-end" sideOffset={9} className={styles.appearanceMenu}>
        <fieldset>
          <legend>{title}</legend>
          <div className={styles.paletteGrid}>
            {palettes.map((option) => (
              <label className={styles.swatch} data-palette={option} key={option}>
                <input
                  type="radio"
                  name={groupId}
                  value={option}
                  checked={palette === option}
                  onChange={() => onChange(option)}
                />
                <span className={styles.sample} aria-hidden="true">
                  Aa
                </span>
                <span>{t(($) => $[`localmm.palette.${option}`], { ns: 'share' })}</span>
                {palette === option && <i className="i-ri-check-line size-4" aria-hidden="true" />}
              </label>
            ))}
          </div>
        </fieldset>
      </PopoverContent>
    </Popover>
  )
}
