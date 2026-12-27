import { describe, expect, it } from "vitest"
import { render, screen } from "@testing-library/react"

import { AuthCard } from "@/components/AuthCard"

describe("AuthCard", () => {
  it("shows the title, the description and the content in one card", () => {
    render(
      <AuthCard title="Sign in" description="Use your passkey">
        <button type="button">Go</button>
      </AuthCard>,
    )

    const card = screen.getByText("Sign in").closest('[data-slot="card"]')
    expect(card).toContainElement(screen.getByText("Use your passkey"))
    expect(card).toContainElement(screen.getByRole("button", { name: "Go" }))
  })

  it("puts extra content before the card, not in it", () => {
    render(
      <AuthCard title="Sign in" description="Use your passkey" above={<h1>My Dojo</h1>}>
        <p>Body</p>
      </AuthCard>,
    )

    const card = screen.getByText("Sign in").closest('[data-slot="card"]') as HTMLElement
    const name = screen.getByRole("heading", { name: "My Dojo" })
    expect(card).not.toContainElement(name)
    expect(
      name.compareDocumentPosition(card) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy()
  })
})
