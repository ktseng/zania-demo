import { useState } from 'react'
import { type Answer, ApiError, ask, deleteDocument, retryAnswer, uploadDocument } from './api'
import { readQuestions } from './files'

type Session = {
  id: string
  answers: Answer[]
  submitted: File | string | null
  expired: boolean
}

export type Operation =
  { kind: 'indexing' | 'generating' | 'sending' | 'closing' } | { kind: 'retry'; answerId: string }

export function useDocumentSession() {
  const [session, setSession] = useState<Session | null>(null)
  const [pending, setPending] = useState<Operation | null>(null)

  async function run(operation: Operation, work: () => Promise<void>) {
    setPending(operation)
    try {
      await work()
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 404) {
        setSession((current) => current && { ...current, expired: true })
      }
      throw cause
    } finally {
      setPending(null)
    }
  }

  function submit(source: File, input: File | string, useOpenAI: boolean) {
    return run({ kind: session ? 'generating' : 'indexing' }, async () => {
      const questions = await readQuestions(input)
      let current = session
      if (!current) {
        const id = await uploadDocument(source, useOpenAI)
        // If the first batch fails, the next attempt can reuse the uploaded document.
        current = { id, answers: [], submitted: null, expired: false }
        setSession(current)
        setPending({ kind: 'generating' })
      }
      const batch = await ask(current.id, questions)
      setSession({ ...current, answers: [...current.answers, ...batch], submitted: input })
    })
  }

  function askMore(question: string) {
    return run({ kind: 'sending' }, async () => {
      if (!session) return
      const batch = await ask(session.id, [question], { use_history: true })
      setSession({ ...session, answers: [...session.answers, ...batch] })
    })
  }

  function retry(answerId: string) {
    return run({ kind: 'retry', answerId }, async () => {
      if (!session) return
      const updated = await retryAnswer(session.id, answerId)
      const answers = session.answers.map((item) => (item.answer_id === answerId ? updated : item))
      setSession({ ...session, answers })
    })
  }

  function close() {
    return run({ kind: 'closing' }, async () => {
      if (session && !session.expired) await deleteDocument(session.id)
      setSession(null)
    })
  }

  return { session, pending, submit, askMore, retry, close }
}
