/**
 * Add Member and Edit Member share one set of fields (#677). These tests pin
 * what the two forms send, and the differences between them.
 */

import { afterEach, describe, expect, it, vi } from "vitest"
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { MemoryRouter, Route, Routes } from "react-router-dom"

import MemberDetailPage from "@/pages/MemberDetailPage"
import MembersPage from "@/pages/MembersPage"

const member = {
  id: "m-1",
  email: "ai@dojo.test",
  first_name: "Ai",
  surname: "Sato",
  display_name: null,
  dob: "1990-01-01",
  join_date: "2024-01-01",
  membership_status: "active",
  is_coach: false,
  is_first_aider: true,
  emergency_contact_name: "Ken Sato",
  emergency_contact_phone: null,
  anonymised_at: null,
  anonymised_by: null,
}

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  })

/** Serve both pages, and return the bodies written with POST or PUT. */
const serve = () => {
  const written: unknown[] = []
  vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
    const url = String(input)
    if (init?.method !== undefined && init.method !== "GET") {
      written.push(JSON.parse(String(init.body)))
      return json(member)
    }
    if (url === "/api/members/m-1") return json(member)
    if (url === "/api/auth/me") return json({ sub: "a", email: "a@dojo.test", role: "admin" })
    if (url === "/api/accounts/me/member" || url.endsWith("/grades/current")) {
      return json({ detail: "Not found" }, 404)
    }
    return json([])
  })
  return written
}

const renderAt = (path: string) =>
  render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="/members" element={<MembersPage />} />
        <Route path="/members/:id" element={<MemberDetailPage />} />
      </Routes>
    </MemoryRouter>,
  )

const openAdd = async () => {
  renderAt("/members")
  await userEvent.click(screen.getByRole("button", { name: "Add member" }))
  return within(await screen.findByRole("dialog", { name: "Add Member" }))
}

const openEdit = async () => {
  renderAt("/members/m-1")
  await userEvent.click(await screen.findByRole("button", { name: "Edit Ai Sato" }))
  return within(await screen.findByRole("form", { name: "Edit member form" }))
}

const statusOptions = async (form: ReturnType<typeof within>) => {
  await userEvent.click(form.getByRole("combobox", { name: "Membership status" }))
  const options = await screen.findAllByRole("option")
  return options.map((option) => option.textContent)
}

afterEach(() => {
  vi.restoreAllMocks()
})

describe("Add Member", () => {
  it("creates a Member from every field", async () => {
    const written = serve()
    const form = await openAdd()

    await userEvent.type(form.getByLabelText("First name *"), "Yuki")
    await userEvent.type(form.getByLabelText("Surname *"), "Mori")
    await userEvent.type(form.getByLabelText("Display name"), "Yuki M")
    await userEvent.type(form.getByLabelText("Email *"), "yuki@dojo.test")
    fireEvent.change(form.getByLabelText("Date of birth"), { target: { value: "1995-05-05" } })
    fireEvent.change(form.getByLabelText("Join date *"), { target: { value: "2026-02-03" } })
    await userEvent.type(form.getByLabelText("Emergency contact name"), "Rin Mori")
    await userEvent.type(form.getByLabelText("Emergency contact phone"), "555-0100")
    await userEvent.click(form.getByRole("checkbox", { name: "Is coach" }))
    await userEvent.click(form.getByRole("button", { name: "Create" }))

    await waitFor(() => expect(written).toHaveLength(1))
    expect(written[0]).toEqual({
      email: "yuki@dojo.test",
      first_name: "Yuki",
      surname: "Mori",
      display_name: "Yuki M",
      dob: "1995-05-05",
      join_date: "2026-02-03",
      membership_status: "active",
      is_coach: true,
      is_first_aider: false,
      emergency_contact_name: "Rin Mori",
      emergency_contact_phone: "555-0100",
    })
  })

  it("does not offer the archived status, nor mention an existing sign-in", async () => {
    serve()
    const form = await openAdd()

    expect(form.getByLabelText("Email *")).not.toHaveAccessibleDescription()
    expect(await statusOptions(form)).toEqual(["Active", "Inactive", "Suspended"])
  })

  it("does not say that a blank date of birth keeps a current one", async () => {
    serve()
    const form = await openAdd()

    expect(form.getByLabelText("Date of birth")).not.toHaveAccessibleDescription()
    expect(form.queryByText(/leave blank to keep/i)).not.toBeInTheDocument()
  })
})

describe("Edit Member", () => {
  it("leaves the date of birth out when it is blank, and sends the rest", async () => {
    const written = serve()
    const form = await openEdit()

    expect(form.getByLabelText("Date of birth")).toHaveValue("")
    await userEvent.click(form.getByRole("checkbox", { name: "Is first aider" }))
    await userEvent.click(form.getByRole("button", { name: "Save changes" }))

    await waitFor(() => expect(written).toHaveLength(1))
    expect(written[0]).toEqual({
      email: "ai@dojo.test",
      first_name: "Ai",
      surname: "Sato",
      display_name: null,
      join_date: "2024-01-01",
      membership_status: "active",
      is_coach: false,
      is_first_aider: false,
      emergency_contact_name: "Ken Sato",
      emergency_contact_phone: null,
    })
  })

  it("says that a blank date of birth keeps the current one", async () => {
    serve()
    const form = await openEdit()

    expect(form.getByText("Leave blank to keep the current date of birth.")).toBeVisible()
    expect(form.getByLabelText("Date of birth")).toHaveAccessibleDescription(
      "Leave blank to keep the current date of birth.",
    )
  })

  it("offers the archived status and explains that the email is the sign-in", async () => {
    serve()
    const form = await openEdit()

    expect(form.getByLabelText("Email *")).toHaveAccessibleDescription(
      /changing it changes their sign-in/i,
    )
    expect(await statusOptions(form)).toEqual(["Active", "Inactive", "Suspended", "Archived"])
  })
})
