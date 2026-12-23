// Keep this proxy confined to the project service; callers cannot choose a remote target.
export function resolveLocalBackendUrl(value = 'http://host.docker.internal:8769') {
  const url = new URL(value)
  if (
    url.protocol !== 'http:' ||
    !['localhost', '127.0.0.1', '[::1]', 'host.docker.internal'].includes(url.hostname) ||
    url.username ||
    url.password ||
    url.search ||
    url.hash ||
    url.pathname !== '/'
  )
    throw new Error('LocalMM backend must be a local HTTP origin')
  return url.origin
}
