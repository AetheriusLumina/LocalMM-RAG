import type { IngestionTask } from './library-contract'

export function summarizeImportTasks(tasks: IngestionTask[]) {
  // Retries can branch from an old failure. Time, not attempt number alone,
  // determines the current state for a source within its library.
  const sorted = [...tasks].sort(
    (a, b) =>
      Date.parse(b.created_at) - Date.parse(a.created_at) ||
      Date.parse(b.updated_at) - Date.parse(a.updated_at) ||
      b.attempt - a.attempt ||
      b.task_id.localeCompare(a.task_id),
  )
  const seen = new Set<string>()
  const current: IngestionTask[] = []
  const history: IngestionTask[] = []
  for (const task of sorted) {
    const source = `${task.library_id}:${task.upload_id}`
    if (seen.has(source)) history.push(task)
    else {
      seen.add(source)
      current.push(task)
    }
  }
  return { current, history }
}
