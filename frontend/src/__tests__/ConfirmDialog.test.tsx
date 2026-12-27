/**
 * ConfirmDialog (#671): the one way to ask before an action, with the
 * `Cancel` focus rule, busy state and inline error every confirm needs.
 */

import { useState } from "react"
import { describe, it, expect, vi } from "vitest"
import { render, screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"

import ConfirmDialog from "@/components/ConfirmDialog"

/** A page that opens the dialog from a button, as every caller does. */
const Harness = ({ onConfirm }: { onConfirm: () => Promise<void> }) => {
  const [open, setOpen] = useState(false)
  return (
    <>
      <button onClick={() => setOpen(true)}>Ask</button>
      <ConfirmDialog
        open={open}
        onClose={() => setOpen(false)}
        title="Delete the thing?"
        description="This cannot be undone."
        actionLabel="Delete"
        busyLabel="Deleting…"
        errorFallback="Failed to delete"
        destructive
        onConfirm={onConfirm}
      />
    </>
  )
}

const openDialog = async (onConfirm: () => Promise<void>) => {
  const user = userEvent.setup()
  render(<Harness onConfirm={onConfirm} />)
  await user.click(screen.getByRole("button", { name: "Ask" }))
  await screen.findByRole("dialog", { name: "Delete the thing?" })
  return user
}

const button = (name: string) => screen.getByRole("button", { name })

describe("ConfirmDialog", () => {
  it("puts Cancel first and focuses it, so Enter on open runs nothing", async () => {
    const onConfirm = vi.fn(async () => {})
    const user = await openDialog(onConfirm)

    await waitFor(() => expect(button("Cancel")).toHaveFocus())
    expect(
      button("Cancel").compareDocumentPosition(button("Delete")) &
        Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy()

    await user.keyboard("{Enter}")

    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument())
    expect(onConfirm).not.toHaveBeenCalled()
  })

  it("cannot be confirmed twice or dismissed while the action runs", async () => {
    let finish = () => {}
    const onConfirm = vi.fn(() => new Promise<void>((resolve) => { finish = resolve }))
    const user = await openDialog(onConfirm)

    await user.dblClick(button("Delete"))

    expect(button("Deleting…")).toBeDisabled()
    expect(button("Cancel")).toBeDisabled()
    await user.keyboard("{Escape}")
    expect(screen.getByRole("dialog")).toBeInTheDocument()
    expect(onConfirm).toHaveBeenCalledTimes(1)

    finish()
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument())
  })

  it("stays open with the error when the action fails, and forgets it on reopen", async () => {
    const onConfirm = vi
      .fn<() => Promise<void>>()
      .mockRejectedValueOnce({ status: 409, message: "The thing is in use" })
      .mockRejectedValueOnce({})
    const user = await openDialog(onConfirm)

    await user.click(button("Delete"))
    expect(await screen.findByRole("alert")).toHaveTextContent("The thing is in use")

    await user.click(button("Delete"))
    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("Failed to delete"))

    await user.click(button("Cancel"))
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument())
    await user.click(button("Ask"))
    await screen.findByRole("dialog")
    expect(screen.queryByRole("alert")).not.toBeInTheDocument()
  })
})
