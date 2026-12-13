import exampleQuestions from '../../examples/questions.json?raw'
import examplePdf from '../../examples/security.pdf?url'

import type { Answer } from './api'

export async function loadExample() {
  const response = await fetch(examplePdf, { signal: AbortSignal.timeout(15_000) })
  if (!response.ok) throw new Error('Could not load the example PDF.')
  return {
    source: new File([await response.blob()], 'security.pdf', { type: 'application/pdf' }),
    questions: new File([exampleQuestions], 'questions.json', { type: 'application/json' }),
  }
}

export async function readQuestions(input: File | string): Promise<string[]> {
  if (typeof input === 'string') return [input.trim()]
  let data: unknown
  try {
    data = JSON.parse(await input.text())
  } catch {
    throw new Error('Upload a valid JSON file.')
  }
  if (!Array.isArray(data) || !data.length || data.length > 25) {
    throw new Error('Provide a JSON array of 1 to 25 questions.')
  }
  return data.map((item: unknown, index) => {
    const text = item && typeof item === 'object' && 'question' in item ? item.question : item
    if (typeof text !== 'string' || !text.trim() || text.length > 2000) {
      throw new Error(`Question ${index + 1} must be text between 1 and 2,000 characters.`)
    }
    return text.trim()
  })
}

export function exportAnswers(answers: Answer[]) {
  const file = new Blob([JSON.stringify(answers, null, 2)], { type: 'application/json' })
  const link = document.createElement('a')
  link.download = 'answers.json'
  link.href = URL.createObjectURL(file)
  link.click()
  setTimeout(() => URL.revokeObjectURL(link.href), 1000)
}
