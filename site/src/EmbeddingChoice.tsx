import { useEffect, useState } from 'react'
import { type EmbeddingOptions, getEmbeddingOptions } from './api'

type Props = {
  options: EmbeddingOptions | null
  onChange: (options: EmbeddingOptions) => void
  locked: boolean
}

function hint(options: EmbeddingOptions | null, locked: boolean) {
  if (!options) return 'Checking settings…'
  if (locked) return 'Fixed until you end this session.'
  if (!options.can_toggle) {
    return options.use_openai ? 'Set by server · OpenAI' : 'Set by server · Local FastEmbed'
  }
  return options.use_openai ? 'Turn off to embed text locally.' : 'Using FastEmbed locally.'
}

export default function EmbeddingChoice({ options, onChange, locked }: Props) {
  const [error, setError] = useState('')

  useEffect(() => {
    if (options || error) return
    const controller = new AbortController()
    getEmbeddingOptions(controller.signal)
      .then(onChange)
      .catch((cause) => {
        if (!controller.signal.aborted) {
          setError(cause instanceof Error ? cause.message : 'Could not load embedding settings.')
        }
      })
    return () => controller.abort()
  }, [onChange, options, error])

  return (
    <>
      <label className="row embedding-choice">
        <span>
          Use OpenAI embeddings
          <small id="embedding-hint">{error ? 'Settings unavailable' : hint(options, locked)}</small>
        </span>
        <input
          type="checkbox"
          role="switch"
          aria-checked={options?.use_openai ?? false}
          aria-label="Use OpenAI embeddings"
          aria-describedby="embedding-hint"
          checked={options?.use_openai ?? false}
          disabled={locked || !options?.can_toggle}
          onChange={(event) => {
            if (options?.can_toggle) onChange({ ...options, use_openai: event.target.checked })
          }}
        />
      </label>
      {error && (
        <div className="error" role="alert">
          {error}
          <button type="button" className="secondary retry" onClick={() => setError('')}>
            Retry settings
          </button>
        </div>
      )}
    </>
  )
}
