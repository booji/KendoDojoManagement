/**
 * Deleting a passkey from Settings asks first (#672): there is no undo, and
 * losing the wrong one can lock someone out on that device.
 */

import { describe, it, expect, vi, beforeEach, afterEach } from "vitest"
import { render, screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { MemoryRouter } from "react-router-dom"

import SettingsPage from "@/pages/SettingsPage"

vi.mock("@/contexts/ThemeProvider", () => ({
  useThemeContext: () => ({ theme: "light", setTheme: () => {} }),
}))

const passkey = (id: string, label: string) => ({
  id,
  label,
  aaguid: null,
  created_at: "2026-01-01T00:00:00Z",
  last_used_at: null,
})

const PHONE = passkey("pk-1", "Phone")
const LAPTOP = passkey("pk-2", "Work laptop")

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status })

const deleteResponse = vi.fn<(url: string) => Promise<Response>>()

const renderSettings = async (passkeys: ReturnType<typeof passkey>[]) => {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input)
      if (init?.method === "DELETE") return deleteResponse(url)
      if (url.endsWith("/auth/passkeys")) return json(passkeys)
      if (url.endsWith("/auth/security-status")) {
        return json({ passkey_count: passkeys.length })
      }
      if (url.endsWith("/recovery/codes/status")) {
        return json({ unused_count: 8, has_set: true })
      }
      if (url.endsWith("/auth/me")) {
        return json({ sub: "acc-1", email: "a@dojo.test", role: "member" })
      }
      if (url.endsWith("/accounts/me/member")) return json({ detail: "None" }, 404)
      return json([])
    }),
  )
  render(<SettingsPage />, { wrapper: MemoryRouter })
  await screen.findByText(passkeys[0].label)
  return userEvent.setup()
}

const askToDeleteLaptop = async () => {
  const user = await renderSettings([PHONE, LAPTOP])
  await user.click(screen.getAllByRole("button", { name: "Delete passkey" })[1])
  return { user, dialog: await screen.findByRole("dialog") }
}

beforeEach(() => {
  deleteResponse.mockReset()
  deleteResponse.mockImplementation(async () => new Response(null, { status: 204 }))
})

afterEach(() => {
  vi.unstubAllGlobals()
})

describe("Deleting a passkey", () => {
  it("names the passkey, and cancelling from the focused Cancel deletes nothing", async () => {
    const { user, dialog } = await askToDeleteLaptop()

    expect(dialog).toHaveTextContent("Work laptop")
    const cancel = within(dialog).getByRole("button", { name: "Cancel" })
    await waitFor(() => expect(cancel).toHaveFocus())
    await user.keyboard("{Enter}")

    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument())
    expect(deleteResponse).not.toHaveBeenCalled()
    expect(screen.getByText("Work laptop")).toBeInTheDocument()
  })

  it("keeps the dialog open with the error when the delete fails", async () => {
    deleteResponse.mockImplementation(async () => json({ detail: "Passkey is locked" }, 500))
    const { user, dialog } = await askToDeleteLaptop()

    await user.click(within(dialog).getByRole("button", { name: "Delete" }))

    expect(await screen.findByRole("alert")).toHaveTextContent("Passkey is locked")
    expect(within(screen.getByRole("dialog")).getByRole("alert")).toBeInTheDocument()
  })

  it("removes the confirmed passkey, and the one left cannot be deleted", async () => {
    const { user, dialog } = await askToDeleteLaptop()

    await user.click(within(dialog).getByRole("button", { name: "Delete" }))

    await waitFor(() => expect(screen.queryByText("Work laptop")).not.toBeInTheDocument())
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument()
    expect(deleteResponse.mock.calls).toEqual([["/api/auth/passkeys/pk-2"]])
    expect(screen.getByText("Phone")).toBeInTheDocument()
    expect(
      screen.getByRole("button", { name: "You need at least one passkey" }),
    ).toBeDisabled()
  })
})
