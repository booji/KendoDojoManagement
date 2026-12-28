/**
 * Membership Status and role badges (#674): the same wording and look on the
 * Members list, Member detail and Settings.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { cleanup, render, screen } from "@testing-library/react"
import { MemoryRouter, Route, Routes } from "react-router-dom"

import MemberDetailPage from "@/pages/MemberDetailPage"
import MembersPage from "@/pages/MembersPage"
import SettingsPage from "@/pages/SettingsPage"
import { ThemeProvider } from "@/contexts/ThemeProvider"

const member = {
  id: "m-1",
  email: "ai@dojo.test",
  first_name: "Ai",
  surname: "Sato",
  display_name: null,
  dob: null,
  join_date: "2024-01-01",
  membership_status: "inactive",
  is_coach: true,
  is_first_aider: true,
  emergency_contact_name: null,
  emergency_contact_phone: null,
  anonymised_at: null,
  anonymised_by: null,
  current_grade_name: null,
}

const RESPONSES: Record<string, unknown> = {
  "/api/members/m-1": member,
  "/api/accounts/me/member": member,
  "/api/members": [member],
  "/api/accounts/me/preferences": { theme: "light" },
  "/api/auth/me": { sub: "admin", email: "admin@dojo.test", role: "admin" },
}

beforeEach(() => {
  vi.stubGlobal("matchMedia", () => ({
    matches: false,
    addEventListener: () => {},
    removeEventListener: () => {},
  }))
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) =>
      new Response(JSON.stringify(RESPONSES[new URL(url, "http://localhost").pathname] ?? []), { status: 200 }),
    ),
  )
})

afterEach(() => {
  // Before the globals go: ThemeProvider calls matchMedia in an effect, and
  // unmounting runs the effects still waiting.
  cleanup()
  vi.unstubAllGlobals()
})

describe.each([
  ["Members", "/members", <MembersPage />],
  ["Member detail", "/members/m-1", <MemberDetailPage />],
  ["Settings", "/settings", <SettingsPage />],
])("member badges on %s", (_page, path, element) => {
  it("shows the Membership Status and both roles as badges", async () => {
    render(
      <ThemeProvider>
        <MemoryRouter initialEntries={[path]}>
          <Routes>
            <Route path={path === "/members/m-1" ? "/members/:id" : path} element={element} />
          </Routes>
        </MemoryRouter>
      </ThemeProvider>,
    )

    // The Members list renders each Member twice: table row and mobile card.
    const [status] = await screen.findAllByLabelText("Membership status: inactive")
    expect(status).toHaveTextContent(/^Inactive$/)
    expect(status).toHaveAttribute("data-variant", "secondary")

    const [coach] = screen.getAllByText("Coach")
    expect(coach).toHaveAttribute("data-variant", "secondary")
    const [firstAider] = screen.getAllByText("First Aider")
    expect(firstAider).toHaveAttribute("data-variant", "outline")
  })
})
