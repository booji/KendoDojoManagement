/** The Create Session dialog starts afresh each time it is opened. */

import { expect, it, vi } from "vitest"
import { render, screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { MemoryRouter } from "react-router-dom"

import SessionsPage from "@/pages/SessionsPage"

vi.mock("@/api/sessions", () => ({
  getSessions: vi.fn().mockResolvedValue([]),
  getSessionTypes: vi.fn().mockResolvedValue([]),
  getSessionsForRange: vi.fn().mockResolvedValue([]),
  createSession: vi.fn(),
  createSessionTemplate: vi.fn(),
}))

vi.mock("@/api/auth", () => ({
  getMe: vi.fn().mockResolvedValue({
    role: "admin",
    sub: "a1",
    email: "admin@dojo.test",
    theme: "system",
  }),
}))

it("reopens with the Markdown fields empty and in edit mode", async () => {
  const user = userEvent.setup()
  render(
    <MemoryRouter>
      <SessionsPage />
    </MemoryRouter>,
  )

  await user.click(await screen.findByRole("button", { name: "Create Session" }))
  await user.type(await screen.findByLabelText(/^Info/), "Bring bogu")
  await user.click(screen.getAllByRole("button", { name: "Preview" })[0])
  expect(screen.queryByLabelText(/^Info/)).not.toBeInTheDocument()

  await user.keyboard("{Escape}")
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument())
  await user.click(screen.getByRole("button", { name: "Create Session" }))

  expect(await screen.findByLabelText(/^Info/)).toHaveValue("")
  expect(screen.getAllByRole("button", { name: "Preview" })).toHaveLength(2)
})
