/**
 * The First-registered Admin's claim runs the same passkey ceremony as every
 * other flow (#714), authorised by the setup token (ADR-0003).
 */

import { describe, it, expect, vi, beforeEach, afterEach } from "vitest"

import { performSetupPasskeyRegistration } from "@/api/setup"

const buffer = () => new Uint8Array([1, 2, 3]).buffer

const claimant = { email: "a@dojo.test", first_name: "Aki", surname: "Abe" }

const options = {
  publicKey: {
    challenge: "AQID",
    user: { id: "AQID", name: "a@dojo.test", displayName: "a@dojo.test" },
    rp: { name: "Dojo" },
  },
}

let fetchMock: ReturnType<typeof vi.fn>
let create: ReturnType<typeof vi.fn>

beforeEach(() => {
  fetchMock = vi
    .fn()
    .mockResolvedValueOnce(new Response(JSON.stringify(options), { status: 200 }))
    .mockResolvedValueOnce(
      new Response(JSON.stringify({ sub: "acc-1", email: claimant.email, role: "admin" }), {
        status: 201,
      }),
    )
  create = vi.fn().mockResolvedValue({
    id: "cred",
    rawId: buffer(),
    type: "public-key",
    response: { clientDataJSON: buffer(), attestationObject: buffer() },
  })
  vi.stubGlobal("fetch", fetchMock)
  vi.stubGlobal("navigator", { credentials: { create } })
})

afterEach(() => {
  vi.unstubAllGlobals()
})

const claim = () => performSetupPasskeyRegistration(claimant, "the-setup-token")

const calls = () =>
  fetchMock.mock.calls.map(([path, init]: [string, RequestInit]) => ({
    path,
    headers: init.headers as Record<string, string>,
    body: JSON.parse(init.body as string),
  }))

describe("performSetupPasskeyRegistration", () => {
  it("sends the setup token on both calls, and the new passkey on the second", async () => {
    const claims = await claim()

    expect(claims).toEqual({ sub: "acc-1", email: claimant.email, role: "admin" })
    const [begin, complete] = calls()
    expect(begin.path).toBe("/api/setup/passkey/begin")
    expect(begin.body).toEqual(claimant)
    expect(complete.path).toBe("/api/setup/passkey/complete")
    expect(complete.body).toEqual({
      email: claimant.email,
      credential: {
        id: "cred",
        rawId: "AQID",
        type: "public-key",
        response: { clientDataJSON: "AQID", attestationObject: "AQID" },
      },
    })
    for (const call of [begin, complete]) {
      expect(call.headers["X-Setup-Token"]).toBe("the-setup-token")
    }
  })

  it("says what to do about a full security key", async () => {
    create.mockRejectedValue(new DOMException("raw browser text", "ConstraintError"))

    await expect(claim()).rejects.toMatchObject({
      message: expect.stringContaining("passkey storage is full"),
    })
  })

  it.each([
    [
      "the site's address does not match WEBAUTHN_RP_ID",
      "SecurityError",
      "The relying party ID is not a registrable domain suffix of the current domain.",
    ],
    [
      "the site's certificate is not trusted",
      "NotAllowedError",
      "WebAuthn is not supported on sites with TLS certificate errors.",
    ],
  ])("shows the browser's own message when %s", async (_, name, message) => {
    create.mockRejectedValue(new DOMException(message, name))

    await expect(claim()).rejects.toMatchObject({ message })
  })

  it("shows the backend's reason for refusing the setup token", async () => {
    fetchMock.mockReset().mockResolvedValue(
      new Response(JSON.stringify({ detail: "Invalid setup token" }), { status: 401 }),
    )

    await expect(claim()).rejects.toMatchObject({ status: 401, message: "Invalid setup token" })
    expect(create).not.toHaveBeenCalled()
  })
})
