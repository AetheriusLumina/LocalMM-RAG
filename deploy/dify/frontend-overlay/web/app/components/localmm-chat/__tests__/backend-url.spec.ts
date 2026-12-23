import { describe, expect, it } from 'vitest'
import { resolveLocalBackendUrl } from '../backend-url'

describe('LocalMM server-only proxy boundary', () => {
  it('accepts the configured local host and keeps the browser away from app-server', () => {
    expect(resolveLocalBackendUrl('http://host.docker.internal:8769')).toBe(
      'http://host.docker.internal:8769',
    )
    expect(resolveLocalBackendUrl('http://127.0.0.1:8769')).toBe('http://127.0.0.1:8769')
  })
  it.each([
    'https://example.com',
    'http://user:password@localhost:8769',
    'file:///secret',
    'http://localhost:8769/private',
    'http://localhost:8769?target=remote',
  ])('rejects a URL outside the fixed local service origin: %s', (value) => {
    expect(() => resolveLocalBackendUrl(value)).toThrow()
  })
})
