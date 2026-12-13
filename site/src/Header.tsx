import { useRef } from 'react'
import Icon from './Icon'

export default function Header() {
  const help = useRef<HTMLDialogElement>(null)
  return (
    <header>
      <div className="wrap row">
        <div className="brand">
          <img src="/folio.svg" width="34" alt="" />
          Folio
        </div>
        <nav>
          <button type="button" onClick={() => help.current?.showModal()}>
            <Icon name="help" /> How it works
          </button>
          <a href="/docs" target="_blank" rel="noreferrer">
            API docs <Icon name="external" size={16} />
          </a>
        </nav>
      </div>
      <dialog ref={help} aria-labelledby="help-title">
        <div className="row">
          <h2 id="help-title">How it works</h2>
          <button type="button" aria-label="Close" onClick={() => help.current?.close()}>
            <Icon name="close" />
          </button>
        </div>
        <h3>1. Choose a source</h3>
        <p>
          Upload a text-based PDF or a JSON object or array. Load the example to try a fictional security
          policy and five questions.
        </p>
        <p>
          When OpenAI embeddings are off, FastEmbed converts text into vectors on the API server. The answer
          model still receives each question and the selected passages.
        </p>
        <h3>2. Add questions</h3>
        <p>
          Type one question or upload a JSON array of up to 25 questions. For example,{' '}
          <code>["Who hosts the service?", "Where are backups stored?"]</code>
        </p>
        <h3>3. Review the evidence</h3>
        <p>
          Open the sources to check each answer against its page or record. Partial answers have gaps. Folio
          withholds answers when the model output or its citations fail validation. Use Retry on a failed or
          unverified question to run it again and keep the other answers.
        </p>
        <h3>4. Continue the conversation</h3>
        <p>
          Type directly in the chat box. Folio uses up to five recent exchanges to understand follow-ups and
          checks the document again. If several topics came up, name the one you mean. Asking a question or
          retrying an answer resets the 30-minute timer. Export answers before refreshing or ending a
          session.
        </p>
      </dialog>
    </header>
  )
}
