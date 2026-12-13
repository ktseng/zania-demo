import { useState } from 'react'
import Icon from './Icon'

type Props = {
  label: string
  file: File | null
  accept: string
  hint: string
  onChange: (file: File | null) => void
}

export default function FileField({ label, file, accept, hint, onChange }: Props) {
  const [dragging, setDragging] = useState(false)
  const [error, setError] = useState('')

  function select(files: FileList) {
    setError('')
    const next = files.item(0)
    if (!next) return
    if (files.length !== 1 || !accept.split(',').some((ext) => next.name.toLowerCase().endsWith(ext))) {
      setError('Choose one file in a supported format.')
    } else if (next.size > 10 * 1024 * 1024 || !next.size) {
      setError('Choose a non-empty file up to 10 MB.')
    } else {
      onChange(next)
    }
  }

  if (file) {
    return (
      <div className="selected">
        <span className="file-badge">
          <Icon name="file" size={21} />
        </span>
        <div>
          <strong title={file.name}>{file.name}</strong>
          <small>{(file.size / 1024).toFixed(1)} KB</small>
        </div>
        <button
          type="button"
          aria-label={`Remove ${file.name}`}
          onClick={() => {
            setError('')
            onChange(null)
          }}
        >
          <Icon name="close" />
        </button>
      </div>
    )
  }

  return (
    <>
      <label
        className={dragging ? 'drop dragging' : 'drop'}
        onDragOver={(event) => {
          event.preventDefault()
          setDragging(true)
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(event) => {
          event.preventDefault()
          setDragging(false)
          select(event.dataTransfer.files)
        }}
      >
        <input
          type="file"
          aria-label={label}
          accept={accept}
          onChange={(event) => {
            if (event.target.files) select(event.target.files)
            event.target.value = ''
          }}
        />
        <span className="upload-icon">
          <Icon name="upload" size={20} />
        </span>
        <span className="drop-label">
          Drop {accept === '.json' ? 'JSON' : 'file'} here or <b>browse</b>
        </span>
        <b className="pick-label">{accept === '.json' ? 'Choose questions file' : 'Choose document'}</b>
        <small>{hint}</small>
      </label>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
    </>
  )
}
