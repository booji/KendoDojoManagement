/** The shared inline success message (#676). */
import { describe, it, expect } from "vitest"
import { render, screen } from "@testing-library/react"

import { SuccessText } from "@/components/ui/success-text"

describe("SuccessText", () => {
  it("is announced to screen readers", () => {
    render(<SuccessText>Saved!</SuccessText>)

    expect(screen.getByRole("status")).toHaveTextContent("Saved!")
  })
})
