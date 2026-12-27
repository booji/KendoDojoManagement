/** The shared error message (#675). */
import { describe, it, expect } from "vitest"
import { render, screen } from "@testing-library/react"

import { ErrorText } from "@/components/ui/error-text"

describe("ErrorText", () => {
  it("announces the message to screen readers", () => {
    render(<ErrorText>Failed to save</ErrorText>)

    expect(screen.getByRole("alert")).toHaveTextContent("Failed to save")
  })

  it("renders nothing when there is no error", () => {
    const { container } = render(<ErrorText>{null}</ErrorText>)

    expect(container).toBeEmptyDOMElement()
  })
})
