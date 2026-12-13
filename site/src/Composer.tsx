import { type RefObject, useState } from 'react'
import Icon from './Icon'

type Props = {
  chatRef: RefObject<HTMLTextAreaElement | null>
  busy: boolean
  sending: boolean
  expired: boolean
  onAsk: (question: string) => Promise<void>
}

export default function Composer({ chatRef, busy, sending, expired, onAsk }: Props) {
  const [text, setText] = useState('')
  const [error, setError] = useState('')

  async function send() {
    if (!text.trim() || busy || expired) return
    setError('')
    try {
      await onAsk(text.trim())
      setText('')
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not answer this question.')
    }
  }

  return (
    <form
      className="composer"
      onSubmit={(event) => {
        event.preventDefault()
        void send()
      }}
    >
      <label htmlFor="ask-more">{expired ? 'Session ended' : 'Ask another question'}</label>
      <div className="message-field">
        <textarea
          ref={chatRef}
          id="ask-more"
          rows={2}
          maxLength={2000}
          placeholder="Type your question…"
          value={text}
          readOnly={busy || expired}
          onChange={(event) => {
            setError('')
            setText(event.target.value)
          }}
          onKeyDown={(event) => {
            if (!expired && event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
              event.preventDefault()
              void send()
            }
          }}
        />
        <button type="submit" disabled={!text.trim() || busy || expired} aria-label="Send question">
          {sending ? <span className="spinner" /> : <Icon name="arrow" size={20} />}
        </button>
      </div>
      {expired && (
        <a href="#inputs" className="session-link">
          Return to inputs to start a new session
        </a>
      )}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
    </form>
  )
}
