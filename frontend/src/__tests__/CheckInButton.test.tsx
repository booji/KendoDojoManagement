/**
 * Tests for CheckInButton (issue #670), the check-in control shared by the
 * Sessions table, the Session cards and the Session page.
 */

import { beforeEach, describe, expect, it, vi } from "vitest"
import { render, screen } from "@testing-library/react"
import userEvent from "@testing-library/user-event"

import CheckInButton from "@/components/CheckInButton"

const mockCheckIn = vi.fn()

vi.mock("@/api/attendance", () => ({
  checkIn: (...args: unknown[]) => mockCheckIn(...args),
}))

beforeEach(() => {
  vi.clearAllMocks()
})

describe.each([
  { size: "full", compact: false },
  { size: "compact", compact: true },
])("CheckInButton ($size)", ({ compact }) => {
  it("is disabled while in flight, then confirms the check-in", async () => {
    const user = userEvent.setup()
    let succeed!: () => void
    mockCheckIn.mockReturnValue(new Promise<void>((resolve) => { succeed = resolve }))
    render(<CheckInButton sessionId="s1" compact={compact} />)

    const button = screen.getByRole("button", { name: /check in/i })
    await user.click(button)
    expect(button).toBeDisabled()
    expect(button).toHaveTextContent("Checking in…")

    succeed()
    expect(await screen.findByRole("status")).toHaveTextContent("Checked in!")
    expect(screen.queryByRole("button")).not.toBeInTheDocument()
  })

  it("shows why check-in failed, and clears it on a successful retry", async () => {
    const user = userEvent.setup()
    mockCheckIn.mockRejectedValueOnce({ status: 403, message: "Check-in window is not open" })
    render(<CheckInButton sessionId="s1" compact={compact} />)

    await user.click(screen.getByRole("button", { name: /check in/i }))
    expect(await screen.findByRole("alert")).toHaveTextContent("Check-in window is not open")

    mockCheckIn.mockResolvedValueOnce({})
    await user.click(screen.getByRole("button", { name: /check in/i }))
    expect(await screen.findByRole("status")).toHaveTextContent("Checked in!")
    expect(screen.queryByRole("alert")).not.toBeInTheDocument()
  })
})
