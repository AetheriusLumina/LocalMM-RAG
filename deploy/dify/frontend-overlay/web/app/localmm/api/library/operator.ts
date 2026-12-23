import { readFileSync } from 'node:fs'

// Server-side configuration only. Never expose the key to React or the Dify workflow.
export function operatorCredentials() {
  const path = process.env.LOCALMM_ACCESS_FILE
  if (!path) return undefined
  const { owner, key } = JSON.parse(readFileSync(path, 'utf8'))
  if (typeof owner !== 'string' || !/^[0-9a-f-]{36}$/.test(owner) ||
      typeof key !== 'string' || !/^[0-9a-f]{64}$/.test(key))
    throw new Error('Invalid pairing configuration')
  return { owner, key }
}

export function serviceHeaders(): Record<string, string> {
  const paired = operatorCredentials()
  return paired ? { 'X-LocalMM-Service': paired.key, 'X-LocalMM-Actor': paired.owner } : {}
}
