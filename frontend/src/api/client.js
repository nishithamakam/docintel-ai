import axios from 'axios'

const API_ROOT = 'http://localhost:8000'
const API_BASE = `${API_ROOT}/api`

const apiClient = axios.create({
  baseURL: API_BASE,
  timeout: 300000,
})

/** Pull a readable message out of an axios or fetch failure. */
export function errorMessage(err, fallback = 'Something went wrong') {
  return err?.response?.data?.detail || err?.message || fallback
}

// ── Documents ──────────────────────────────────────────────────
export async function uploadDocument(file, onProgress) {
  const formData = new FormData()
  formData.append('file', file)
  const response = await apiClient.post('/upload', formData, {
    headers: { 'Content-Type': 'multipart/form-data' },
    onUploadProgress: (e) => {
      if (onProgress && e.total) {
        onProgress(Math.round((e.loaded / e.total) * 100))
      }
    },
  })
  return response.data
}

export async function listDocuments() {
  const response = await apiClient.get('/documents')
  return response.data
}

export async function deleteDocument(docId) {
  const response = await apiClient.delete(`/documents/${encodeURIComponent(docId)}`)
  return response.data
}

// ── Chat ───────────────────────────────────────────────────────
export async function askQuestion(question, history = [], docIds = null) {
  const response = await apiClient.post('/chat', {
    question,
    history,
    doc_ids: docIds && docIds.length > 0 ? docIds : null,
  })
  return response.data
}

/**
 * Streaming ask — POSTs to /chat/stream and invokes onEvent for each
 * Server-Sent Event as it arrives.
 *
 * Event shapes (discriminated by `type`):
 *   question | step | sources | token | answer | trust | done | error
 *
 * axios cannot expose a readable stream in the browser, so this uses fetch.
 * Pass an AbortSignal to let the caller cancel an in-flight answer.
 */
export async function askQuestionStream(
  question,
  history = [],
  docIds = null,
  onEvent,
  signal,
) {
  const response = await fetch(`${API_BASE}/chat/stream`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      question,
      history,
      doc_ids: docIds && docIds.length > 0 ? docIds : null,
    }),
    signal,
  })

  if (!response.ok) {
    // FastAPI error responses are JSON: { detail: "..." }
    let detail = `Request failed (${response.status})`
    try {
      const body = await response.json()
      if (body?.detail) detail = body.detail
    } catch {
      // non-JSON body — keep the status-based message
    }
    throw new Error(detail)
  }

  if (!response.body) {
    throw new Error('Streaming is not supported by this browser.')
  }

  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''

  // SSE frames are separated by a blank line; a frame may straddle chunks,
  // so we keep the trailing partial frame in `buffer` until it completes.
  for (;;) {
    const { done, value } = await reader.read()
    if (done) break

    buffer += decoder.decode(value, { stream: true })
    const frames = buffer.split('\n\n')
    buffer = frames.pop() ?? ''

    for (const frame of frames) {
      const dataLine = frame
        .split('\n')
        .find((line) => line.startsWith('data:'))
      if (!dataLine) continue

      try {
        onEvent(JSON.parse(dataLine.slice(5).trim()))
      } catch {
        // Ignore an unparseable frame rather than killing the stream
      }
    }
  }
}

// ── Health ─────────────────────────────────────────────────────
export async function checkHealth() {
  const response = await axios.get(`${API_ROOT}/health`)
  return response.data
}
