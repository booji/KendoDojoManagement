/**
 * The Grade card on the Member detail page (#565).
 *
 * A Member's current Grade is their latest *confirmed* Promotion, and that
 * rule lives on the server: the card shows what GET
 * /members/{id}/grades/current answers (404 means Mukyū). It does not derive
 * the Grade from the history list.
 */

import { describe, it, expect, vi, beforeEach } from "vitest"
import { render, screen, waitFor, within } from "@testing-library/react"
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

  it("holds the other entries' actions until an approval has refreshed", async () => {
    // The refresh replaces the whole list, so a slow one would otherwise bring
    // back an entry rejected in the meantime.
    const pendingNidan = { ...pendingShodan, id: "e2", display_name: "Nidan (2-dan)" }
    let history: () => Response | Promise<Response> = () => json([pendingShodan, pendingNidan])
    serve({
      ...baseRoutes,
      [`/api/members/${MEMBER_ID}/grades`]: () => history(),
      [`/api/members/${MEMBER_ID}/grades/current`]: () => json({ detail: "None" }, 404),
      [`/api/members/${MEMBER_ID}/grades/e1/approve`]: () =>
        json({ ...pendingShodan, status: "confirmed", assigned_by: "admin" }),
    })

    renderPage()
    await userEvent.click(await screen.findByRole("button", { name: /show grade history/i }))
    history = () => new Promise<Response>(() => {})
    await userEvent.click(screen.getByRole("button", { name: "Approve Shodan (1-dan)" }))

    expect(screen.getByRole("button", { name: "Reject Nidan (2-dan)" })).toBeDisabled()
  })
})

describe.each([
  {
    name: "setting a grade as an Admin",
    routes: {},
    open: "Edit member grade",
    select: "Select grade",
    submit: "Save grade",
    path: "grades",
    saved:
      "The grade was saved, but the current grade could not be refreshed. Reload the page to see it.",
  },
  {
    name: "submitting your own grade as a Member",
    routes: {
      "/api/auth/me": () => json({ sub: "ai", email: "ai@dojo.test", role: "member" }),
      "/api/accounts/me/member": () => json(member),
    },
    open: "Submit my grade",
    select: "Select grade to propose",
    submit: "Submit grade proposal",
    path: "grades/propose",
    saved:
      "The grade was submitted, but the grade history could not be refreshed. Reload the page to see it.",
  },
])("$name", ({ routes, open, select, submit, path, saved }) => {
  const historyUrl = `/api/members/${MEMBER_ID}/grades`
  const saveUrl = `/api/members/${MEMBER_ID}/${path}`

  /** Serve the page with a history GET and a save POST that a test can change. */
  const setup = () => {
    const answers = {
      history: () => json([]),
      save: () => json({ ...pendingShodan }, 201),
    }
    const saves = vi.fn()
    vi.spyOn(global, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : (input as Request).url
      if (url === saveUrl && init?.method === "POST") {
        saves()
        return answers.save()
      }
      if (url === historyUrl) return answers.history()
      if (url === `${historyUrl}/current`) return json({ detail: "None" }, 404)
      const all: Record<string, () => Response> = { ...baseRoutes, ...routes }
      return all[url]?.() ?? json([])
    })
    renderPage()
    return { answers, saves }
  }

  const fillAndSubmit = async () => {
    await userEvent.click(await screen.findByRole("button", { name: open }))
    await userEvent.click(await screen.findByRole("combobox", { name: select }))
    await userEvent.click(await screen.findByRole("option", { name: "Shodan (1-dan)" }))
    await userEvent.click(screen.getByRole("button", { name: submit }))
  }

  it("closes the dialog and says it was saved when only the refresh fails", async () => {
    const { answers, saves } = setup()
    await screen.findByText("Mukyū")
    answers.history = () => json({ detail: "Boom" }, 500)

    await fillAndSubmit()

    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument())
    expect(screen.getByRole("alert")).toHaveTextContent(saved)
    expect(saves).toHaveBeenCalledTimes(1)
  })

  it("says it was saved even when the history had never loaded", async () => {
    const { answers } = setup()
    answers.history = () => json({ detail: "Boom" }, 500)
    expect(await screen.findByText("Boom")).toBeInTheDocument()

    await fillAndSubmit()

    expect(await screen.findByText(saved)).toBeInTheDocument()
  })

  it("shows why the save failed in the dialog, and lets it be retried", async () => {
    const { answers, saves } = setup()
    answers.save = () => json({ detail: "Refused by the server" }, 422)

    await fillAndSubmit()

    const dialog = await screen.findByRole("dialog")
    expect(await within(dialog).findByRole("alert")).toHaveTextContent("Refused by the server")

    answers.save = () => json(pendingShodan, 201)
    answers.history = () => json([pendingShodan])
    await userEvent.click(within(dialog).getByRole("button", { name: submit }))

    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument())
    expect(screen.queryByRole("alert")).not.toBeInTheDocument()
    expect(screen.getByRole("button", { name: "Show grade history (1)" })).toBeInTheDocument()
    expect(saves).toHaveBeenCalledTimes(2)
  })
})
