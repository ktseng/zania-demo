import { readFile } from 'node:fs/promises'
import { expect, test } from '@playwright/test'
import questions from '../../examples/questions.json' with { type: 'json' }
import type { Answer } from '../src/api'

function answered(question: string, index: number): Answer {
  return {
    question,
    answer_id: `answer-${index}`,
    status: 'answered',
    answer: 'AWS hosts the service.',
    sources: [{ location: 'Page 2', quote: 'AWS' }],
  }
}

test.beforeEach(async ({ page }) => {
  await page.route('**/api/**', (route) => route.abort())
  await page.route('**/api/embedding-options', (route) =>
    route.fulfill({ json: { use_openai: false, can_toggle: false } }),
  )
  await page.route(
    '**/api/documents',
    (route) => route.fulfill({ status: 201, json: { document_id: 'policy' } }),
    { times: 1 },
  )
})

test('retry replaces only the failed answer in the exported batch', async ({ page }) => {
  const answers = questions.map(answered)
  const failed = { ...answers[2], status: 'failed', answer: 'Model timeout.', sources: [] }
  await page.route('**/policy/answers', (route) => {
    expect(route.request().postDataJSON()).toEqual({ questions })
    return route.fulfill({ json: answers.map((answer, index) => (index === 2 ? failed : answer)) })
  })
  await page.route('**/policy/answers/answer-2/retry', (route) => route.fulfill({ json: answers[2] }))

  await page.goto('/')
  await page.getByRole('button', { name: 'Load example' }).click()
  await page.getByRole('button', { name: 'Generate answers' }).click()
  await expect(page.getByText('4 answered · 1 failed')).toBeVisible()
  await page.getByRole('button', { name: 'Retry question 3' }).click()
  await expect(page.getByText('5 answered')).toBeVisible()

  const download = page.waitForEvent('download')
  await page.getByRole('button', { name: 'Export JSON' }).click()
  const file = await (await download).path()
  expect(JSON.parse(await readFile(file, 'utf8'))).toEqual(answers)
})

test('an expired session keeps the draft and answers available on mobile', async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 800 })
  await page.route('**/policy/answers', (route) => {
    const { use_history } = route.request().postDataJSON()
    return use_history
      ? route.fulfill({ status: 404, json: { detail: 'Document unavailable.' } })
      : route.fulfill({ json: questions.map(answered) })
  })

  await page.goto('/')
  await page.getByRole('button', { name: 'Load example' }).click()
  await page.getByRole('button', { name: 'Generate answers' }).click()
  const chat = page.getByPlaceholder('Type your question…')
  await chat.fill('Which regions?')
  await chat.press('Enter')
  await expect(page.getByRole('alert')).toContainText('Document unavailable')
  await expect(chat).toHaveValue('Which regions?')
  await expect(page.getByRole('button', { name: 'Send question' })).toBeDisabled()
  await expect(page.getByRole('button', { name: 'Export JSON' })).toBeEnabled()
  const requests: string[] = []
  page.on('request', (request) => {
    if (request.method() === 'POST') requests.push(request.url())
  })
  await page.getByRole('button', { name: 'Start new session' }).click()
  await expect(page.getByRole('button', { name: 'Generate answers' })).toBeEnabled()
  await expect(page.getByRole('alert')).toHaveCount(0)
  expect(requests).toEqual([])
})
