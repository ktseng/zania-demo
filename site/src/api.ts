const answerStatuses = ['answered', 'partial', 'not_found', 'unverified', 'failed'] as const

export type Answer = {
  answer_id: string
  question: string
  answer: string
  status: (typeof answerStatuses)[number]
  sources: { location: string; quote: string }[]
}

export type EmbeddingOptions = {
  use_openai: boolean
  can_toggle: boolean
}

export class ApiError extends Error {
  readonly status: number

  constructor(response: Response, message: string) {
    const id = response.headers.get('X-Request-ID')
    super(id ? `${message} (Request ID ${id})` : message)
    this.status = response.status
  }
}

function isObject(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function isId(value: unknown): value is string {
  return typeof value === 'string' && /^[a-zA-Z0-9_-]+$/.test(value)
}

function isAnswer(value: unknown): value is Answer {
  return (
    isObject(value) &&
    isId(value.answer_id) &&
    typeof value.question === 'string' &&
    typeof value.answer === 'string' &&
    answerStatuses.some((status) => status === value.status) &&
    Array.isArray(value.sources) &&
    value.sources.every(
      (source: unknown) =>
        isObject(source) && typeof source.location === 'string' && typeof source.quote === 'string',
    )
  )
}

async function request(path: string, init: RequestInit) {
  // A batch can run as long as the proxy's ten-minute timeout. Never replay a POST automatically.
  const timeout = AbortSignal.timeout(init.method === 'POST' ? 600_000 : 15_000)
  const signal = init.signal ? AbortSignal.any([init.signal, timeout]) : timeout
  let response: Response
  let data: unknown
  try {
    response = await fetch(`/api/${path}`, { ...init, signal, cache: 'no-store' })
    if (response.status !== 204) {
      data = await response.json().catch((cause) => {
        if (cause instanceof SyntaxError) return null
        throw cause
      })
    }
  } catch {
    if (timeout.aborted) throw new Error('The request timed out. Please try again.')
    throw new Error('Could not reach the API. Check your connection and try again.')
  }
  if (!response.ok) {
    const detail =
      isObject(data) && typeof data.detail === 'string'
        ? data.detail
        : 'The API could not complete the request. Please try again.'
    throw new ApiError(response, detail)
  }
  return { response, data }
}

function invalidResponse(response: Response) {
  return new ApiError(response, 'The API returned an unexpected response. Please try again.')
}

export async function getEmbeddingOptions(signal: AbortSignal): Promise<EmbeddingOptions> {
  const { response, data } = await request('embedding-options', { signal })
  if (!isObject(data) || typeof data.use_openai !== 'boolean' || typeof data.can_toggle !== 'boolean') {
    throw invalidResponse(response)
  }
  return { use_openai: data.use_openai, can_toggle: data.can_toggle }
}

export async function uploadDocument(source: File, useOpenAIEmbeddings: boolean) {
  const files = new FormData()
  files.append('document', source)
  files.append('use_openai_embeddings', String(useOpenAIEmbeddings))
  const { response, data } = await request('documents', { method: 'POST', body: files })
  if (!isObject(data) || !isId(data.document_id)) {
    throw invalidResponse(response)
  }
  return data.document_id
}

export async function ask(
  documentId: string,
  questions: string[],
  context?: { use_history: boolean },
): Promise<Answer[]> {
  const { response, data } = await request(`documents/${documentId}/answers`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ questions, ...context }),
  })
  if (
    !Array.isArray(data) ||
    !data.every(isAnswer) ||
    data.length !== questions.length ||
    data.some((item, i) => item.question !== questions[i]) ||
    new Set(data.map((item) => item.answer_id)).size !== data.length
  ) {
    throw invalidResponse(response)
  }
  return data
}

export async function retryAnswer(documentId: string, answerId: string) {
  const { response, data } = await request(`documents/${documentId}/answers/${answerId}/retry`, {
    method: 'POST',
  })
  if (!isAnswer(data) || data.answer_id !== answerId) throw invalidResponse(response)
  return data
}

export async function deleteDocument(documentId: string) {
  try {
    await request(`documents/${documentId}`, { method: 'DELETE' })
  } catch (cause) {
    if (!(cause instanceof ApiError && cause.status === 404)) throw cause
  }
}
