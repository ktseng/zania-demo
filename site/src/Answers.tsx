import { type RefObject, useEffect, useRef, useState } from 'react'
import type { Answer } from './api'
import Composer from './Composer'
import { exportAnswers } from './files'
import Icon from './Icon'
import type { Operation } from './useDocumentSession'

const statuses = {
  answered: 'Answered',
  partial: 'Partial',
  not_found: 'Not found',
  unverified: 'Unverified',
  failed: 'Failed',
} satisfies Record<Answer['status'], string>

function summarize(items: Answer[]) {
  return Object.entries(statuses)
    .map(([status, label]) => {
      const count = items.filter((item) => item.status === status).length
      return count ? `${count} ${label.toLowerCase()}` : ''
    })
    .filter(Boolean)
    .join(' · ')
}

type ResultProps = {
  item: Answer
  number: number
  disabled: boolean
  retrying: boolean
  onRetry: () => Promise<void>
}

function Result({ item, number, disabled, retrying, onRetry }: ResultProps) {
  const [error, setError] = useState('')

  async function retry() {
    setError('')
    try {
      await onRetry()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not retry this question.')
    }
  }

  return (
    <article id={`question-${number}`}>
      <div className="row">
        <span className="number">Question {number}</span>
        <span className={`status ${item.status}`}>{statuses[item.status]}</span>
      </div>
      <h3>{item.question}</h3>
      <p>{item.answer}</p>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {(item.status === 'failed' || item.status === 'unverified') && (
        <button
          type="button"
          className="secondary retry"
          aria-label={`${retrying ? 'Retrying' : 'Retry'} question ${number}`}
          disabled={disabled}
          onClick={retry}
        >
          {retrying ? <span className="spinner" /> : <Icon name="retry" size={16} />}
          {retrying ? 'Retrying…' : 'Retry'}
        </button>
      )}
      {item.sources.length > 0 && (
        <details>
          <summary>
            <Icon name="book" size={16} />
            {item.sources.length === 1 ? 'View source' : 'View sources'} ({item.sources.length})
            <Icon name="down" size={15} />
          </summary>
          {item.sources.map(({ location, quote }) => (
            <blockquote key={`${location}:${quote}`}>
              <strong>{location}</strong>
              {quote}
            </blockquote>
          ))}
        </details>
      )}
    </article>
  )
}

type AnswersProps = {
  items: Answer[]
  pending: Operation | null
  expired: boolean
  chatRef: RefObject<HTMLTextAreaElement | null>
  onRetry: (answerId: string) => Promise<void>
  onAsk: (question: string) => Promise<void>
}

export default function Answers({ items, pending, expired, chatRef, onRetry, onAsk }: AnswersProps) {
  const results = useRef<HTMLDivElement>(null)
  const previousCount = useRef(0)
  const busy = pending !== null
  const searching = pending?.kind === 'indexing' || pending?.kind === 'generating'

  useEffect(() => {
    const start = previousCount.current
    previousCount.current = items.length
    if (!items.length) return
    if (start) {
      results.current?.querySelector(`#question-${start + 1}`)?.scrollIntoView({ block: 'nearest' })
    } else if (window.matchMedia('(max-width: 840px), (max-height: 540px)').matches) {
      results.current?.scrollIntoView({ block: 'start' })
    }
  }, [items.length])

  return (
    <div className="result-area" ref={results}>
      <section className="panel answers" aria-labelledby="answers-label" aria-busy={busy}>
        <div className="row answers-header">
          <h2 id="answers-label">
            <Icon name="messages" size={21} /> Answers <span>{items.length}</span>
          </h2>
          <a href="#inputs" className="back-to-inputs">
            <Icon name="arrow" size={16} /> Inputs
          </a>
          <button
            type="button"
            className="secondary"
            disabled={!items.length || busy}
            onClick={() => exportAnswers(items)}
          >
            <Icon name="download" size={16} /> Export JSON
          </button>
        </div>
        <p role="status" className={items.length > 1 ? 'outcomes' : 'sr-only'}>
          {items.length > 0 && summarize(items)}
        </p>
        {!items.length && (
          <div className="empty" role="status">
            {searching ? <div className="spinner" /> : <img src="/evidence.svg" alt="" />}
            <h3>{searching ? 'Finding evidence…' : 'Your answers will appear here'}</h3>
            <p>
              {searching
                ? 'Searching the document and checking citations.'
                : 'Add a document and questions to get answers with supporting excerpts.'}
            </p>
          </div>
        )}
        {items.map((item, index) => (
          <Result
            key={item.answer_id}
            item={item}
            number={index + 1}
            disabled={busy || expired}
            retrying={pending?.kind === 'retry' && pending.answerId === item.answer_id}
            onRetry={() => onRetry(item.answer_id)}
          />
        ))}
        {items.length > 0 && (
          <Composer
            chatRef={chatRef}
            busy={busy}
            expired={expired}
            sending={pending?.kind === 'sending'}
            onAsk={onAsk}
          />
        )}
      </section>
    </div>
  )
}
