// Thin fetch wrapper used by every REST call. Mirrors the FastAPI error contract:
// most failures come back as `{"detail": "..."}` (FastAPI's HTTPException shape).
export async function request(path, options) {
  const response = await fetch(path, options)
  if (!response.ok) {
    const body = await response.json().catch(() => null)
    throw new Error(typeof body?.detail === 'string' ? body.detail : `${path}: ${response.status}`)
  }
  return response.json()
}
