/**
 * Two reads answer 404 for "there is none", which is not a failure (#343,
 * #716). Any other refusal still is.
 */

import { afterEach, describe, expect, it, vi } from "vitest"

import { getMyMember } from "@/api/accounts"
import { getCurrentGrade } from "@/api/grades"

const respondWith = (status: number, detail: string) =>
  vi.stubGlobal(
    "fetch",
    vi.fn().mockResolvedValue(new Response(JSON.stringify({ detail }), { status })),
  )

afterEach(() => {
  vi.unstubAllGlobals()
})

describe.each([
  ["getMyMember", getMyMember],
  ["getCurrentGrade", () => getCurrentGrade("member-1")],
])("%s", (_, read) => {
  it("is null on a 404", async () => {
    respondWith(404, "No record")

    expect(await read()).toBeNull()
  })

  it("throws any other refusal, with the backend's message", async () => {
    respondWith(403, "Access denied")

    await expect(read()).rejects.toEqual({ status: 403, message: "Access denied" })
  })
})
