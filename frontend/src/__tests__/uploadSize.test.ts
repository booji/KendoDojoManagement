/**
 * An image over its limit is refused before it is sent (#730). The server
 * stops reading an oversized request, which a browser may report only as a
 * dropped connection.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { uploadDojoBackground, uploadDojoLogo } from "@/api/settings"

const MB = 1024 * 1024
const image = (size: number) => new File([new Uint8Array(size)], "a.png", { type: "image/png" })

let fetchMock: ReturnType<typeof vi.fn>

beforeEach(() => {
  fetchMock = vi.fn().mockResolvedValue(new Response("{}", { status: 200 }))
  vi.stubGlobal("fetch", fetchMock)
})

afterEach(() => {
  vi.unstubAllGlobals()
})

describe.each([
  ["logo", uploadDojoLogo, 2 * MB, "Logo must be 2 MB or smaller"],
  ["background", uploadDojoBackground, 5 * MB, "Background must be 5 MB or smaller"],
])("uploading a %s", (_, upload, limit, message) => {
  it("sends one at the limit", async () => {
    await upload(image(limit))

    expect(fetchMock).toHaveBeenCalledOnce()
  })

  it("refuses one over it without sending it", async () => {
    await expect(upload(image(limit + 1))).rejects.toMatchObject({ message })

    expect(fetchMock).not.toHaveBeenCalled()
  })
})
