/**
 * The Grade card in Settings (#707): a Member's own Grade and Grade History,
 * and where they submit a Grade. What saving and refreshing do is covered with
 * the Admin's card in MemberDetailGradeCard.test.tsx.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { render, screen, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { MemoryRouter } from "react-router-dom"

import SettingsPage from "@/pages/SettingsPage"

vi.mock("@/contexts/ThemeProvider", () => ({
  useThemeContext: () => ({ theme: "light", setTheme: () => {} }),
}))

const MEMBER_ID = "aaaaaaaa-0000-0000-0000-000000000001"

const member = {
  id: MEMBER_ID,
  email: "ai@dojo.test",
  first_name: "Ai",
  surname: "Sato",
  display_name: null,
  dob: "1990-01-01",
  join_date: "2024-01-01",
  membership_status: "active",
  is_coach: false,
  is_first_aider: false,
  emergency_contact_name: null,
  emergency_contact_phone: null,
  anonymised_at: null,
  anonymised_by: null,
}

const confirmedShodan = {
  id: "e1",
  member_id: MEMBER_ID,
  grade: "SHODAN",
  display_name: "Shodan (1-dan)",
  promoted_at: "2024-01-01T10:00:00+00:00",
  status: "confirmed",
}

const pendingNidan = {
  id: "e2",
  member_id: MEMBER_ID,
  grade: "NIDAN",
  display_name: "Nidan (2-dan)",
  promoted_at: "2025-01-01T10:00:00+00:00",
  status: "pending",
}

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status })

const renderSettings = (role: "admin" | "member", mine: typeof member | null = member) => {
  const routes: Record<string, () => Response> = {
    "/api/auth/me": () => json({ sub: "ai", email: "ai@dojo.test", role }),
    "/api/accounts/me/member": () => (mine ? json(mine) : json({ detail: "None" }, 404)),
    "/api/auth/security-status": () => json({ passkey_count: 2 }),
    "/api/auth/recovery/codes/status": () => json({ unused_count: 8, has_set: true }),
    [`/api/members/${MEMBER_ID}/grades`]: () => json([confirmedShodan, pendingNidan]),
    [`/api/members/${MEMBER_ID}/grades/current`]: () =>
      json({ grade: "SHODAN", display_name: "Shodan (1-dan)", awarded_at: "2024-01-01" }),
  }
  const fetchMock = vi.fn(async (input: RequestInfo | URL) => routes[String(input)]?.() ?? json([]))
  vi.stubGlobal("fetch", fetchMock)
  render(<SettingsPage />, { wrapper: MemoryRouter })
  return fetchMock
}

beforeEach(() => {
  vi.restoreAllMocks()
})

afterEach(() => {
  vi.unstubAllGlobals()
})

describe("the Grade card in Settings", () => {
  it("shows a Member their current Grade and their history, with what is pending", async () => {
    renderSettings("member")

    expect(await screen.findByText("Shodan (1-dan)")).toBeInTheDocument()
    await userEvent.click(await screen.findByRole("button", { name: "Show grade history (2)" }))

    const nidan = screen.getByText("Nidan (2-dan)").closest("li")!
    expect(within(nidan).getByText("awaiting confirmation")).toBeInTheDocument()
    expect(within(nidan).queryByRole("button")).not.toBeInTheDocument()
  })

  it("offers a Member the way to submit a Grade", async () => {
    renderSettings("member")

    expect(await screen.findByRole("button", { name: "Submit my grade" })).toBeEnabled()
    expect(screen.queryByRole("button", { name: "Edit member grade" })).not.toBeInTheDocument()
  })

  it("says what a blank date means", async () => {
    renderSettings("member")
    await userEvent.click(await screen.findByRole("button", { name: "Submit my grade" }))

    expect(screen.getByText("Leave blank for today.")).toBeVisible()
    expect(screen.getByLabelText("Date awarded (optional)")).toHaveAccessibleDescription(
      "Leave blank for today.",
    )
  })

  it("shows an Admin their own Grade, with nothing to submit or approve", async () => {
    renderSettings("admin")

    expect(await screen.findByText("Shodan (1-dan)")).toBeInTheDocument()
    await userEvent.click(screen.getByRole("button", { name: "Show grade history (2)" }))
    expect(
      screen.queryByRole("button", { name: /Submit my grade|Edit member grade|Approve|Reject/ }),
    ).not.toBeInTheDocument()
  })
})
