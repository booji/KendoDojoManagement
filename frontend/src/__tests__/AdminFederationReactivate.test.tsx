/** An inactive federation stays in the Admin catalogue, to be reactivated (#702). */

import { afterEach, describe, expect, it, vi } from "vitest"
import { render, screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"

import { AdminFederationCatalogue } from "@/pages/AdminFederationsPage"

const jsonResponse = (body: unknown): Response =>
  ({ ok: true, status: 200, json: () => Promise.resolve(body) }) as unknown as Response

afterEach(() => {
  vi.unstubAllGlobals()
})

/**
 * Answers as the server does: only the Admin catalogue has inactive
 * federations. `deactivated` holds the answer to a DELETE back.
 */
const installServer = (deactivated: Promise<void> = Promise.resolve()) => {
  const searches: (string | null)[] = []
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
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const { pathname: path, searchParams } = new URL(String(input), "http://localhost")
      if (init?.method === "DELETE") {
        await deactivated
        federation.is_active = false
      }
      if (init?.method === "PUT") Object.assign(federation, JSON.parse(String(init.body)))
      if (path === "/api/federations/fed-1") return jsonResponse({ ...federation })
      const search = searchParams.get("search")
      searches.push(search)
      const listed = path === "/api/federations/catalogue" || federation.is_active
      const found = federation.name.toLowerCase().startsWith((search ?? "").toLowerCase())
      return jsonResponse(listed && found ? [{ ...federation }] : [])
    }),
  )
  return { searches }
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

  it("keeps it there when it is switched off in the Edit dialog", async () => {
    const user = userEvent.setup()
    installServer()
    render(<AdminFederationCatalogue />)

    await user.click(await screen.findByRole("button", { name: "Edit British Kendo Association" }))
    const dialog = await screen.findByRole("dialog")
    await user.click(within(dialog).getByRole("switch", { name: "Active" }))
    await user.click(within(dialog).getByRole("button", { name: "Save" }))

    expect(
      await screen.findByRole("switch", { name: "Reactivate federation" }),
    ).toBeInTheDocument()
  })

  it("keeps it in a filtered list, and keeps the filter", async () => {
    const user = userEvent.setup()
    const { searches } = installServer()
    render(<AdminFederationCatalogue />)
    await user.type(await screen.findByLabelText("Search federations"), "british")
    await waitFor(() => expect(searches).toContain("british"))

    await user.click(await screen.findByRole("switch", { name: "Deactivate federation" }))

    await screen.findByRole("switch", { name: "Reactivate federation" })
    expect(searches.at(-1)).toBe("british")
  })

  it("shows the list for a filter that changed while it was in flight", async () => {
    const user = userEvent.setup()
    let answer = () => {}
    const { searches } = installServer(new Promise((resolve) => (answer = resolve)))
    render(<AdminFederationCatalogue />)
    await user.click(await screen.findByRole("switch", { name: "Deactivate federation" }))
    await user.type(screen.getByLabelText("Search federations"), "british")
    await waitFor(() => expect(searches).toContain("british"))
    await screen.findByRole("switch", { name: "Deactivate federation" })

    answer()

    await screen.findByRole("switch", { name: "Reactivate federation" })
    expect(searches.at(-1)).toBe("british")
  })
})
