/** Tests for the error `checkIn` throws when the backend refuses with a 403 (#670). */

import { afterEach, describe, expect, it, vi } from "vitest"

import { checkIn } from "@/api/attendance"

const refuseWith = (body: string) =>
  vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response(body, { status: 403 }))

afterEach(() => {
  vi.restoreAllMocks()
})

describe("checkIn on a 403", () => {
  it("passes the backend's message through", async () => {
    refuseWith(JSON.stringify({ detail: "No member record for this user" }))

    await expect(checkIn("s1")).rejects.toEqual({
      status: 403,
      message: "No member record for this user",
    })
  })

  it.each([
    ["too_early", "opens_at", "Check-in is not open yet"],
    ["closed", "closes_at", "Check-in has closed"],
  ])("keeps the reason and boundary of a %s refusal, and says which it was", async (reason, field, message) => {
    const boundary = "2026-04-20T18:00:00+00:00"
    refuseWith(JSON.stringify({ detail: { reason, [field]: boundary } }))

    await expect(checkIn("s1")).rejects.toEqual({
      status: 403,
      reason,
      boundary,
      message,
    })
  })

  it("falls back to a generic message when the body has none", async () => {
    refuseWith("<html>Forbidden</html>")

    await expect(checkIn("s1")).rejects.toEqual({
      status: 403,
      message: "Check-in is not currently allowed",
    })
  })
})
