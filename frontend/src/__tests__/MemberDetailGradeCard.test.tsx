/**
 * The Grade card on the Member detail page (#565).
 *
 * A Member's current Grade is their latest *confirmed* Promotion, and that
 * rule lives on the server: the card shows what GET
 * /members/{id}/grades/current answers (404 means Mukyū). It does not derive
 * the Grade from the history list.
 */

import { describe, it, expect, vi, beforeEach } from "vitest"
import { render, screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { MemoryRouter, Route, Routes } from "react-router-dom"

import MemberDetailPage from "@/pages/MemberDetailPage"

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

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  })

/** Answer the page's requests; anything not listed is an empty list. */
const serve = (routes: Record<string, () => Response | Promise<Response>>) =>
  vi.spyOn(global, "fetch").mockImplementation(async (input) => {
    const url = typeof input === "string" ? input : (input as Request).url
    return routes[url]?.() ?? json([])
  })

const baseRoutes = {
  [`/api/members/${MEMBER_ID}`]: () => json(member),
  "/api/auth/me": () => json({ sub: "admin", email: "admin@dojo.test", role: "admin" }),
  "/api/accounts/me/member": () => json({ detail: "Not found" }, 404),
}

const pendingShodan = {
  id: "e1",
  member_id: MEMBER_ID,
  grade: "SHODAN",
  display_name: "Shodan (1-dan)",
  promoted_at: "2025-01-01T10:00:00+00:00",
  assigned_by: null,
  status: "pending",
}

const renderPage = () =>
  render(
    <MemoryRouter initialEntries={[`/members/${MEMBER_ID}`]}>
      <Routes>
        <Route path="/members/:id" element={<MemberDetailPage />} />
      </Routes>
    </MemoryRouter>,
  )

beforeEach(() => {
  vi.restoreAllMocks()
})

describe("current Grade", () => {
  it("shows the Grade the server reports as current", async () => {
    serve({
      ...baseRoutes,
      [`/api/members/${MEMBER_ID}/grades`]: () => json([]),
      [`/api/members/${MEMBER_ID}/grades/current`]: () =>
        json({ grade: "NIDAN", display_name: "Nidan (2-dan)", awarded_at: "2025-01-01" }),
    })

    renderPage()

    expect(await screen.findByText("Nidan (2-dan)")).toBeInTheDocument()
    expect(screen.queryByText("Mukyū")).not.toBeInTheDocument()
  })

  it("asks the server again after an Admin approves a pending Promotion", async () => {
    const pending = {
      id: "e1",
      member_id: MEMBER_ID,
      grade: "SHODAN",
      display_name: "Shodan (1-dan)",
      promoted_at: "2025-01-01T10:00:00+00:00",
      assigned_by: null,
      status: "pending",
    }
    let approved = false
    serve({
      ...baseRoutes,
      [`/api/members/${MEMBER_ID}/grades`]: () => json([pending]),
      [`/api/members/${MEMBER_ID}/grades/current`]: () =>
        approved
          ? json({ grade: "SHODAN", display_name: "Shodan (1-dan)", awarded_at: "2025-01-01" })
          : json({ detail: "No grade history found" }, 404),
      [`/api/members/${MEMBER_ID}/grades/e1/approve`]: () => {
        approved = true
        return json({ ...pending, status: "confirmed", assigned_by: "admin" })
      },
    })

    renderPage()
    expect(await screen.findByText("Mukyū")).toBeInTheDocument()

    await userEvent.click(screen.getByRole("button", { name: /show grade history/i }))
    await userEvent.click(screen.getByRole("button", { name: "Approve Shodan (1-dan)" }))

    await waitFor(() => expect(screen.queryByText("Mukyū")).not.toBeInTheDocument())
  })
})

describe("pending Promotion actions", () => {
  it("puts the destructive action before the primary one", async () => {
    serve({
      ...baseRoutes,
      [`/api/members/${MEMBER_ID}/grades`]: () =>
        json([
          {
            id: "e1",
            member_id: MEMBER_ID,
            grade: "SHODAN",
            display_name: "Shodan (1-dan)",
            promoted_at: "2025-01-01T10:00:00+00:00",
            assigned_by: null,
            status: "pending",
          },
        ]),
      [`/api/members/${MEMBER_ID}/grades/current`]: () => json({ detail: "None" }, 404),
    })

    renderPage()
    await userEvent.click(await screen.findByRole("button", { name: /show grade history/i }))

    const actions = screen.getAllByRole("button", { name: /^(Approve|Reject) Shodan/ })
    expect(actions.map((b) => b.textContent)).toEqual(["Reject", "Approve"])
  })

  it.each([
    { action: "Approve", path: "grades/e1/approve", refusal: "Approval refused by the server" },
    { action: "Reject", path: "grades/e1", refusal: "Rejection refused by the server" },
  ])(
    "shows why $action failed, keeps the entry, and clears the error on retry",
    async ({ action, path, refusal }) => {
      let answer: () => Response | Promise<Response> = () => json({ detail: refusal }, 409)
      serve({
        ...baseRoutes,
        [`/api/members/${MEMBER_ID}/grades`]: () => json([pendingShodan]),
        [`/api/members/${MEMBER_ID}/grades/current`]: () => json({ detail: "None" }, 404),
        [`/api/members/${MEMBER_ID}/${path}`]: () => answer(),
      })

      renderPage()
      await userEvent.click(await screen.findByRole("button", { name: /show grade history/i }))
      await userEvent.click(screen.getByRole("button", { name: `${action} Shodan (1-dan)` }))

      expect(await screen.findByRole("alert")).toHaveTextContent(refusal)
      expect(screen.getByText("awaiting confirmation")).toBeInTheDocument()
      expect(screen.getByRole("button", { name: "Approve Shodan (1-dan)" })).toBeEnabled()
      expect(screen.getByRole("button", { name: "Reject Shodan (1-dan)" })).toBeEnabled()

      // Held open, so the error must go when the retry starts, not when it ends.
      answer = () => new Promise<Response>(() => {})
      await userEvent.click(screen.getByRole("button", { name: `${action} Shodan (1-dan)` }))

      expect(screen.queryByRole("alert")).not.toBeInTheDocument()
    },
  )

  it("does not report a failed approval when only the refresh fails", async () => {
    const pendingNidan = {
      ...pendingShodan,
      id: "e2",
      grade: "NIDAN",
      display_name: "Nidan (2-dan)",
    }
    let current = () => json({ detail: "None" }, 404)
    const approve = (entry: typeof pendingShodan) => () =>
      json({ ...entry, status: "confirmed", assigned_by: "admin" })
    serve({
      ...baseRoutes,
      [`/api/members/${MEMBER_ID}/grades`]: () => json([pendingShodan, pendingNidan]),
      [`/api/members/${MEMBER_ID}/grades/current`]: () => current(),
      [`/api/members/${MEMBER_ID}/grades/e1/approve`]: approve(pendingShodan),
      [`/api/members/${MEMBER_ID}/grades/e2/approve`]: approve(pendingNidan),
    })

    renderPage()
    await userEvent.click(await screen.findByRole("button", { name: /show grade history/i }))
    current = () => json({ detail: "Boom" }, 500)
    await userEvent.click(screen.getByRole("button", { name: "Approve Shodan (1-dan)" }))

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "The grade was approved, but the current grade could not be refreshed. Reload the page to see it.",
    )
    expect(
      screen.queryByRole("button", { name: "Approve Shodan (1-dan)" }),
    ).not.toBeInTheDocument()

    // The next refresh that works makes the message untrue, so it goes.
    current = () =>
      json({ grade: "NIDAN", display_name: "Nidan (2-dan)", awarded_at: "2025-01-01" })
    await userEvent.click(screen.getByRole("button", { name: "Approve Nidan (2-dan)" }))

    await waitFor(() => expect(screen.queryByRole("alert")).not.toBeInTheDocument())
    expect(screen.queryByText("Mukyū")).not.toBeInTheDocument()
  })
})
