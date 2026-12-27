import { useState } from "react"
import { describe, expect, it } from "vitest"
import { render, screen } from "@testing-library/react"
import userEvent from "@testing-library/user-event"

import MarkdownField from "@/components/MarkdownField"

const Harness = () => {
  const [value, setValue] = useState("")
  const [preview, setPreview] = useState(false)
  return (
    <MarkdownField
      id="info"
      label="Info"
      value={value}
      onChange={setValue}
      preview={preview}
      onTogglePreview={() => setPreview((p) => !p)}
    />
  )
}

describe("MarkdownField", () => {
  it("switches between the raw text and its rendered preview", async () => {
    const user = userEvent.setup()
    render(<Harness />)

    await user.type(screen.getByLabelText("Info"), "Bring **bogu**")
    await user.click(screen.getByRole("button", { name: "Preview" }))
    expect(screen.getByText("bogu").tagName).toBe("STRONG")

    await user.click(screen.getByRole("button", { name: "Edit" }))
    expect(screen.getByLabelText("Info")).toHaveValue("Bring **bogu**")
  })

  it("says so when there is nothing to preview", async () => {
    render(<Harness />)
    await userEvent.click(screen.getByRole("button", { name: "Preview" }))
    expect(screen.getByText("Nothing to preview")).toBeInTheDocument()
  })
})
