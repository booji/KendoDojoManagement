/** An inactive federation stays in the Admin catalogue, to be reactivated (#702). */

import { afterEach, describe, expect, it, vi } from "vitest"
import { render, screen, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"

import { AdminFederationCatalogue } from "@/pages/AdminFederationsPage"

const jsonResponse = (body: unknown): Response =>
  ({ ok: true, status: 200, json: () => Promise.resolve(body) }) as unknown as Response

afterEach(() => {
  vi.unstubAllGlobals()
})

/** Answers as the server does: only the Admin catalogue has inactive federations. */
const installServer = () => {
  const federation = {
    id: "fed-1",
    name: "British Kendo Association",
    abbreviation: "BKA",
    iso_code: "GB",
    website: null,
    continental_grouping: "Europe",
    type: "National",
    is_pinned: false,
    is_active: true,
  }
  vi.stubGlobal(
    "fetch",
    vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const path = String(input).split("?")[0]
      if (init?.method === "DELETE") federation.is_active = false
      if (init?.method === "PUT") Object.assign(federation, JSON.parse(String(init.body)))
      if (path === "/api/federations/fed-1") return Promise.resolve(jsonResponse({ ...federation }))
      const listed = path === "/api/federations/catalogue" || federation.is_active
      return Promise.resolve(jsonResponse(listed ? [{ ...federation }] : []))
    }),
  )
}

describe("Deactivating a federation", () => {
  it("keeps it in the catalogue as Inactive, with the switch that reactivates it", async () => {
    const user = userEvent.setup()
    installServer()
    render(<AdminFederationCatalogue />)

    await user.click(await screen.findByRole("switch", { name: "Deactivate federation" }))

    const reactivate = await screen.findByRole("switch", { name: "Reactivate federation" })
    const row = screen.getByRole("row", { name: /British Kendo Association/ })
    expect(within(row).getByText("Inactive")).toBeInTheDocument()

    await user.click(reactivate)

    await screen.findByRole("switch", { name: "Deactivate federation" })
    expect(screen.queryByText("Inactive")).not.toBeInTheDocument()
  })
})
