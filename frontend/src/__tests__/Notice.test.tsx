/** The shared warning box (#676). */
import { describe, it, expect } from "vitest"
import { render, screen } from "@testing-library/react"

import { Notice } from "@/components/ui/notice"

describe("Notice", () => {
  it("shows its content under the role the caller gives it", () => {
    render(<Notice role="alert">You are using a recovery session</Notice>)

    expect(screen.getByRole("alert")).toHaveTextContent("You are using a recovery session")
  })
})
