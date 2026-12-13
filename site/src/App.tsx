import { useRef, useState } from 'react'
import Answers from './Answers'
import type { EmbeddingOptions } from './api'
import EmbeddingChoice from './EmbeddingChoice'
import FileField from './FileField'
import { loadExample } from './files'
import Header from './Header'
import Icon from './Icon'
import { useDocumentSession } from './useDocumentSession'

export default function App() {
  const { session, pending, submit, askMore, retry, close } = useDocumentSession()
  const [source, setSource] = useState<File | null>(null)
  const [questions, setQuestions] = useState<File | null>(null)
  const [typing, setTyping] = useState(false)
  const [text, setText] = useState('')
  const [loadingExample, setLoadingExample] = useState(false)
  const [error, setError] = useState('')
  const [embeddings, setEmbeddings] = useState<EmbeddingOptions | null>(null)
  const chat = useRef<HTMLTextAreaElement>(null)

  const busy = loadingExample || pending !== null
  const input = typing ? text.trim() : questions
  const generating = pending?.kind === 'indexing' || pending?.kind === 'generating'
  const progress = pending?.kind === 'indexing' ? 'Indexing document…' : 'Generating answers…'
  const action = session?.answers.length ? 'Add to answers' : 'Generate answers'

  function changeMode(toTyping: boolean) {
    setTyping(toTyping)
    setError('')
  }

  function setFiles(document: File | null, batch: File | null) {
    setSource(document)
    setQuestions(batch)
    setText('')
    changeMode(false)
  }

  async function closeDocument(clearQuestions = false) {
    try {
      await close()
      if (clearQuestions) setFiles(null, null)
      else setSource(null)
      setError('')
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not end this session.')
    }
  }

  async function handleExample() {
    setError('')
    setLoadingExample(true)
    try {
      const example = await loadExample()
      setFiles(example.source, example.questions)
    } catch {
      setError('Could not load the example files. Please try again.')
    } finally {
      setLoadingExample(false)
    }
  }

  async function submitForm() {
    if (busy) return
    setError('')
    if (session?.expired) return close()
    if (!source || !input || !embeddings) return
    try {
      await submit(source, input, embeddings.use_openai)
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not generate answers.')
    }
  }

  function focusChat() {
    chat.current?.focus({ preventScroll: true })
    chat.current?.scrollIntoView({ block: 'center' })
  }

  return (
    <>
      <Header />
      <main className="wrap" id="inputs">
        <div className="intro row">
          <div>
            <h1>Document Q&amp;A</h1>
            <p>Ask questions about a document and check the sources behind each answer.</p>
          </div>
          <button
            type="button"
            className="secondary example"
            onClick={session ? () => closeDocument(true) : handleExample}
            disabled={busy}
          >
            <Icon name={session ? 'close' : 'example'} /> {session ? 'End session' : 'Load example'}
          </button>
        </div>
        <div className="workspace">
          <form
            className="panel inputs"
            onSubmit={(event) => {
              event.preventDefault()
              void submitForm()
            }}
          >
            <fieldset disabled={busy}>
              <h2>
                <Icon name="file" size={20} /> Source document
              </h2>
              <FileField
                label="Source document"
                file={source}
                accept=".pdf,.json"
                hint="PDF or JSON · Up to 10 MB"
                onChange={(file) => {
                  if (!file) return void closeDocument()
                  setSource(file)
                  setError('')
                }}
              />
              <hr />
              <h2>
                <Icon name="messages" size={20} /> Questions
              </h2>
              <fieldset className="switch" aria-label="Question input">
                <button type="button" aria-pressed={!typing} onClick={() => changeMode(false)}>
                  <Icon name="code" size={17} /> JSON file
                </button>
                <button type="button" aria-pressed={typing} onClick={() => changeMode(true)}>
                  <Icon name="edit" size={16} /> Type question
                </button>
              </fieldset>
              {typing ? (
                <textarea
                  value={text}
                  maxLength={2000}
                  aria-label="Question"
                  placeholder="Which cloud providers do you rely on?"
                  onChange={(event) => {
                    setText(event.target.value)
                    setError('')
                  }}
                />
              ) : (
                <FileField
                  label="Questions file"
                  file={questions}
                  accept=".json"
                  hint="JSON array · Up to 25 questions"
                  onChange={(file) => {
                    setQuestions(file)
                    setError('')
                  }}
                />
              )}
              <EmbeddingChoice options={embeddings} locked={!!session} onChange={setEmbeddings} />
              {error && (
                <p className="error" role="alert">
                  {error}
                </p>
              )}
              {session?.expired ? (
                <button type="submit" className="primary">
                  Start new session <Icon name="arrow" />
                </button>
              ) : input && input === session?.submitted ? (
                <button type="button" className="primary" onClick={focusChat}>
                  Ask another question <Icon name="down" />
                </button>
              ) : (
                <button
                  type="submit"
                  className="primary"
                  aria-live="polite"
                  disabled={!embeddings || !source || !input}
                >
                  {generating ? progress : action}
                  {generating ? <span className="spinner" /> : <Icon name="arrow" />}
                </button>
              )}
              {session && (
                <small className="session-note">
                  {session.expired
                    ? 'Session ended. Export any answers before starting over.'
                    : 'Session ends 30 minutes after your last question or retry.'}
                </small>
              )}
            </fieldset>
          </form>
          <Answers
            key={session?.id}
            items={session?.answers ?? []}
            pending={pending}
            expired={session?.expired ?? false}
            chatRef={chat}
            onRetry={retry}
            onAsk={askMore}
          />
        </div>
      </main>
    </>
  )
}
