/**
 * The Grade card (#565): an Admin's on the Member detail page, and a Member's
 * own in User Settings (#707).
 *
 * A Member's current Grade is their latest *confirmed* Promotion, and that
 * rule lives on the server: the card shows what GET
 * /members/{id}/grades/current answers (404 means Mukyū). It does not derive
 * the Grade from the history list.
 */

import { afterEach, describe, it, expect, vi, beforeEach } from "vitest"
import { act, render, screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { MemoryRouter, Route, Routes } from "react-router-dom"

import MemberDetailPage from "@/pages/MemberDetailPage"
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
}

/** User Settings, for a Member unless `role` says otherwise. */
const settingsRoutes = (role: "admin" | "member" = "member") => ({
  "/api/auth/me": () => json({ sub: "ai", email: "ai@dojo.test", role }),
  "/api/accounts/me/member": () => json(member),
  "/api/auth/security-status": () => json({ passkey_count: 2 }),
  "/api/auth/recovery/codes/status": () => json({ unused_count: 8, has_set: true }),
})

const pendingShodan = {
  id: "e1",
  member_id: MEMBER_ID,
  grade: "SHODAN",
  display_name: "Shodan (1-dan)",
  promoted_at: "2025-01-01T10:00:00+00:00",
  assigned_by: null,
  status: "pending",
}

const nidan = { grade: "NIDAN", display_name: "Nidan (2-dan)", awarded_at: "2025-01-01" }

/** A request that the test answers when it chooses. */
const deferred = () => {
  let resolve: (response: Response) => void = () => {}
  const promise = new Promise<Response>((r) => (resolve = r))
  return { promise, resolve }
}

// Written out, not built, so that a wrong word in the page fails here.
const REFRESH_MESSAGES = {
  saved: {
    historyStale:
      "The grade was saved, but the grade history could not be refreshed. Reload the page to see it.",
    currentStale:
      "The grade was saved, but the current grade could not be refreshed. Reload the page to see it.",
    bothStale:
      "The grade was saved, but the current grade and the grade history could not be refreshed. Reload the page to see them.",
  },
  submitted: {
    historyStale:
      "The grade was submitted, but the grade history could not be refreshed. Reload the page to see it.",
    currentStale:
      "The grade was submitted, but the current grade could not be refreshed. Reload the page to see it.",
    bothStale:
      "The grade was submitted, but the current grade and the grade history could not be refreshed. Reload the page to see them.",
  },
}

const renderPage = () =>
  render(
    <MemoryRouter initialEntries={[`/members/${MEMBER_ID}`]}>
      <Routes>
        <Route path="/members/:id" element={<MemberDetailPage />} />
      </Routes>
    </MemoryRouter>,
  )

const renderSettings = () => render(<SettingsPage />, { wrapper: MemoryRouter })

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

  it.each([
    {
      fails: "the history",
      historyFails: true,
      currentFails: false,
      message:
        "The grade was approved, but the grade history could not be refreshed. Reload the page to see it.",
    },
    {
      fails: "the current grade",
      historyFails: false,
      currentFails: true,
      message:
        "The grade was approved, but the current grade could not be refreshed. Reload the page to see it.",
    },
    {
      fails: "both",
      historyFails: true,
      currentFails: true,
      message:
        "The grade was approved, but the current grade and the grade history could not be refreshed. Reload the page to see them.",
    },
  ])(
    "shows the approval and names what is stale when $fails cannot be refreshed",
    async ({ historyFails, currentFails, message }) => {
      const confirmed = { ...pendingShodan, status: "confirmed", assigned_by: "admin" }
      const boom = () => json({ detail: "Boom" }, 500)
      let approved = false
      serve({
        ...baseRoutes,
        [`/api/members/${MEMBER_ID}/grades`]: () => {
          if (!approved) return json([pendingShodan])
          // The second entry can only have come from the refresh.
          return historyFails ? boom() : json([confirmed, { ...confirmed, id: "e2" }])
        },
        [`/api/members/${MEMBER_ID}/grades/current`]: () => {
          if (!approved) return json({ detail: "None" }, 404)
          return currentFails ? boom() : json(nidan)
        },
        [`/api/members/${MEMBER_ID}/grades/e1/approve`]: () => {
          approved = true
          return json(confirmed)
        },
      })

      renderPage()
      await userEvent.click(await screen.findByRole("button", { name: /show grade history/i }))
      await userEvent.click(screen.getByRole("button", { name: "Approve Shodan (1-dan)" }))

      expect(await screen.findByRole("alert")).toHaveTextContent(message)
      expect(screen.queryByText("awaiting confirmation")).not.toBeInTheDocument()
      expect(screen.getAllByRole("listitem")).toHaveLength(historyFails ? 1 : 2)
      expect(screen.getByText(currentFails ? "Mukyū" : "Nidan (2-dan)")).toBeInTheDocument()
    },
  )

  it("clears the message about a failed refresh once a later one works", async () => {
    const pendingNidan = {
      ...pendingShodan,
      id: "e2",
      grade: "NIDAN",
      display_name: "Nidan (2-dan)",
    }
    let current = () => json({ detail: "None" }, 404)
    let entries = [pendingShodan, pendingNidan]
    const approve = (entry: typeof pendingShodan) => () => {
      const confirmed = { ...entry, status: "confirmed" }
      entries = entries.map((e) => (e.id === entry.id ? confirmed : e))
      return json(confirmed)
    }
    serve({
      ...baseRoutes,
      [`/api/members/${MEMBER_ID}/grades`]: () => json(entries),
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

  it("holds every other grade action until an approval has refreshed", async () => {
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
    expect(screen.getByRole("button", { name: "Edit member grade" })).toBeDisabled()
  })
})

describe.each([
  {
    name: "setting a grade as an Admin",
    routes: {},
    renderCard: renderPage,
    open: "Edit member grade",
    select: "Select grade",
    submit: "Save grade",
    path: "grades",
    ...REFRESH_MESSAGES.saved,
  },
  {
    name: "submitting your own grade as a Member",
    routes: settingsRoutes(),
    renderCard: renderSettings,
    open: "Submit my grade",
    select: "Select grade to propose",
    submit: "Submit grade proposal",
    path: "grades/propose",
    ...REFRESH_MESSAGES.submitted,
  },
])("$name", ({ routes, renderCard, open, select, submit, path, historyStale, currentStale, bothStale }) => {
  const historyUrl = `/api/members/${MEMBER_ID}/grades`
  const saveUrl = `/api/members/${MEMBER_ID}/${path}`

  type Answer = () => Response | Promise<Response>

  /** Serve the page with grade requests whose answers a test can change. */
  const setup = () => {
    const answers: Record<"history" | "current" | "save", Answer> = {
      history: () => json([]),
      current: () => json({ detail: "None" }, 404),
      save: () => json({ ...pendingShodan }, 201),
    }
    const saves = vi.fn()
    vi.spyOn(global, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : (input as Request).url
      if (url === saveUrl && init?.method === "POST") {
        saves(JSON.parse(String(init.body)))
        return answers.save()
      }
      if (url === historyUrl) return answers.history()
      if (url === `${historyUrl}/current`) return answers.current()
      const all: Record<string, () => Response> = { ...baseRoutes, ...routes }
      return all[url]?.() ?? json([])
    })
    renderCard()
    return { answers, saves }
  }

  const fillAndSubmit = async (date?: string) => {
    await userEvent.click(await screen.findByRole("button", { name: open }))
    await userEvent.click(await screen.findByRole("combobox", { name: select }))
    await userEvent.click(await screen.findByRole("option", { name: "Shodan (1-dan)" }))
    if (date) await userEvent.type(screen.getByLabelText("Date awarded (optional)"), date)
    await userEvent.click(screen.getByRole("button", { name: submit }))
  }

  const boom = () => json({ detail: "Boom" }, 500)

  it.each([
    { fails: "the history", history: boom, current: undefined, message: historyStale },
    { fails: "the current grade", history: undefined, current: boom, message: currentStale },
    { fails: "both", history: boom, current: boom, message: bothStale },
  ])(
    "closes the dialog, shows what arrived and names what did not when $fails cannot be refreshed",
    async ({ history, current, message }) => {
      const { answers, saves } = setup()
      await screen.findByText("Mukyū")
      answers.history = history ?? (() => json([pendingShodan]))
      answers.current = current ?? (() => json(nidan))

      await fillAndSubmit()

      await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument())
      expect(screen.getByRole("alert")).toHaveTextContent(message)
      expect(screen.getByText(current ? "Mukyū" : "Nidan (2-dan)")).toBeInTheDocument()
      expect(screen.queryAllByRole("button", { name: /grade history \(1\)/ })).toHaveLength(
        history ? 0 : 1,
      )
      expect(saves).toHaveBeenCalledTimes(1)
    },
  )

  it("cannot be closed while the save runs", async () => {
    const { answers } = setup()
    answers.save = () => new Promise<Response>(() => {})

    await fillAndSubmit()
    await userEvent.keyboard("{Escape}")

    const dialog = screen.getByRole("dialog")
    expect(within(dialog).queryByRole("button", { name: "Close" })).not.toBeInTheDocument()
    for (const button of within(dialog).getAllByRole("button")) expect(button).toBeDisabled()
  })

  it("closes once saved, and allows no second write until the refresh has landed", async () => {
    const { answers } = setup()
    await screen.findByText("Mukyū")
    const refresh = deferred()
    answers.history = () => refresh.promise

    await fillAndSubmit()
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument())
    expect(screen.getByRole("button", { name: open })).toBeDisabled()

    refresh.resolve(json([pendingShodan]))
    await waitFor(() => expect(screen.getByRole("button", { name: open })).toBeEnabled())
    expect(screen.getByRole("button", { name: /grade history \(1\)/ })).toBeInTheDocument()
  })

  describe("the date awarded", () => {
    const zone = process.env.TZ
    afterEach(() => {
      if (zone === undefined) delete process.env.TZ
      else process.env.TZ = zone
    })

    // The card shows a date in the viewer's zone, so it has to be sent as one.
    it.each([
      { tz: "America/New_York", sent: "2020-05-17T04:00:00.000Z" },
      { tz: "Europe/London", sent: "2020-05-16T23:00:00.000Z" },
    ])("is the day that was picked, in $tz", async ({ tz, sent }) => {
      process.env.TZ = tz
      const { answers, saves } = setup()
      answers.history = () => json([{ ...pendingShodan, promoted_at: sent }])

      await fillAndSubmit("2020-05-17")

      await waitFor(() =>
        expect(saves).toHaveBeenCalledWith({ grade: "SHODAN", awarded_at: sent }),
      )
      await waitFor(() => expect(screen.getByRole("button", { name: open })).toBeEnabled())
      const show = screen.queryByRole("button", { name: /^Show grade history/ })
      if (show) await userEvent.click(show)
      expect(screen.getByText("17 May 2020")).toBeInTheDocument()
    })

    it("cannot be later than today, by the viewer's own calendar", async () => {
      process.env.TZ = "Europe/London"
      vi.useFakeTimers({ toFake: ["Date"], now: new Date("2026-06-30T23:30:00Z") })
      try {
        setup()
        await userEvent.click(await screen.findByRole("button", { name: open }))
        expect(screen.getByLabelText("Date awarded (optional)")).toHaveAttribute(
          "max",
          "2026-07-01",
        )
      } finally {
        vi.useRealTimers()
      }
    })
  })

  it("shows why a save failed after Esc was pressed while it ran", async () => {
    const { answers } = setup()
    const save = deferred()
    answers.save = () => save.promise

    await fillAndSubmit()
    await userEvent.keyboard("{Escape}")
    save.resolve(json({ detail: "Refused by the server" }, 422))

    const dialog = await screen.findByRole("dialog")
    expect(await within(dialog).findByRole("alert")).toHaveTextContent("Refused by the server")
    await userEvent.keyboard("{Escape}")
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument())
  })

  it.each([
    { late: "answers", answer: () => json([]) },
    { late: "fails", answer: boom },
  ])("ignores a first load that $late after the refresh", async ({ answer }) => {
    const { answers } = setup()
    const firstLoad = deferred()
    answers.history = () => firstLoad.promise
    await screen.findByRole("button", { name: open })
    answers.history = () => json([pendingShodan])
    await fillAndSubmit()
    await screen.findByRole("button", { name: /grade history \(1\)/ })

    await act(async () => firstLoad.resolve(answer()))

    expect(screen.getByRole("button", { name: /grade history \(1\)/ })).toBeInTheDocument()
    expect(screen.queryByRole("alert")).not.toBeInTheDocument()
  })

  it("says it was saved even when the history had never loaded", async () => {
    const { answers } = setup()
    answers.history = () => json({ detail: "Boom" }, 500)
    expect(await screen.findByText("Boom")).toBeInTheDocument()

    await fillAndSubmit()

    expect(await screen.findByText(historyStale)).toBeInTheDocument()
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
    expect(screen.getByRole("button", { name: /grade history \(1\)/ })).toBeInTheDocument()
    expect(saves).toHaveBeenCalledTimes(2)
  })
})

describe("the card in User Settings", () => {
  const pendingNidan = { ...pendingShodan, id: "e2", display_name: "Nidan (2-dan)" }

  const openSettings = (role: "admin" | "member") => {
    serve({
      ...settingsRoutes(role),
      [`/api/members/${MEMBER_ID}/grades`]: () =>
        json([{ ...pendingShodan, status: "confirmed" }, pendingNidan]),
      [`/api/members/${MEMBER_ID}/grades/current`]: () =>
        json({ grade: "SHODAN", display_name: "Shodan (1-dan)", awarded_at: "2025-01-01" }),
    })
    renderSettings()
  }

  it("shows a Member their current Grade and their history, with what is pending", async () => {
    openSettings("member")

    expect(await screen.findByText("Shodan (1-dan)")).toBeInTheDocument()
    await userEvent.click(await screen.findByRole("button", { name: "Show grade history (2)" }))

    const nidan = screen.getByText("Nidan (2-dan)").closest("li")!
    expect(within(nidan).getByText("awaiting confirmation")).toBeInTheDocument()
    expect(within(nidan).queryByRole("button")).not.toBeInTheDocument()
  })

  it("shows a Member their submission awaiting confirmation, without opening the history", async () => {
    let entries: (typeof pendingShodan)[] = []
    serve({
      ...settingsRoutes(),
      [`/api/members/${MEMBER_ID}/grades`]: () => json(entries),
      [`/api/members/${MEMBER_ID}/grades/current`]: () => json({ detail: "None" }, 404),
      [`/api/members/${MEMBER_ID}/grades/propose`]: () => {
        entries = [pendingShodan]
        return json(pendingShodan, 201)
      },
    })
    renderSettings()
    await userEvent.click(await screen.findByRole("button", { name: "Submit my grade" }))
    await userEvent.click(screen.getByRole("combobox", { name: "Select grade to propose" }))
    await userEvent.click(await screen.findByRole("option", { name: "Shodan (1-dan)" }))
    await userEvent.click(screen.getByRole("button", { name: "Submit grade proposal" }))

    expect(await screen.findByText("awaiting confirmation")).toBeVisible()
  })

  it("offers a Member the way to submit a Grade", async () => {
    openSettings("member")

    expect(await screen.findByRole("button", { name: "Submit my grade" })).toBeEnabled()
    expect(screen.queryByRole("button", { name: "Edit member grade" })).not.toBeInTheDocument()
  })

  it("says what a blank date means", async () => {
    openSettings("member")
    await userEvent.click(await screen.findByRole("button", { name: "Submit my grade" }))

    expect(screen.getByText("Leave blank for today.")).toBeVisible()
    expect(screen.getByLabelText("Date awarded (optional)")).toHaveAccessibleDescription(
      "Leave blank for today.",
    )
  })

  it("shows an Admin their own Grade, with nothing to submit or approve", async () => {
    openSettings("admin")

    expect(await screen.findByText("Shodan (1-dan)")).toBeInTheDocument()
    await userEvent.click(screen.getByRole("button", { name: "Show grade history (2)" }))
    expect(
      screen.queryByRole("button", { name: /Submit my grade|Edit member grade|Approve|Reject/ }),
    ).not.toBeInTheDocument()
  })
})
