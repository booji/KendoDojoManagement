import { apiFetch, throwApiError } from "@/api/client"
import { createPasskey, getPasskey } from "@/lib/passkeyCeremony"

import type { ApiError } from "@/api/client"
import type { PasskeyCreationOptions, PasskeyRequestOptions } from "@/lib/passkeyCeremony"

export type RegisterResponse = {
  sub: string
  email: string
  role: "admin" | "member"
  show_nudge?: boolean
}

export type LoginResponse = {
  detail: string
}

export type AccountClaims = {
  sub: string
  email: string
  role: "admin" | "member"
}

// Re-exported for the many call sites that already import them from here.
export { isApiError, throwApiError } from "@/api/client"
export type { ApiError } from "@/api/client"

export const getMe = async (): Promise<AccountClaims> => {
  const res = await apiFetch("/api/auth/me")

  if (res.status === 401 || res.status === 403) {
    throw { status: res.status, message: "Not authenticated" } satisfies ApiError
  }
  if (!res.ok) {
    throw { status: res.status, message: "Failed to fetch user" } satisfies ApiError
  }

  return res.json() as Promise<AccountClaims>
}

export const logout = async (): Promise<void> => {
  await apiFetch("/api/auth/logout", { method: "POST" })
}

// Ends every sign-in of the caller's Account, this device's included (#487).
export const signOutEverywhere = async (): Promise<void> => {
  const res = await apiFetch("/api/auth/sign-out-everywhere", { method: "POST" })
  if (!res.ok) await throwApiError(res, "Couldn't sign out everywhere")
}

export const loginPasskeyBegin = async (email: string): Promise<PasskeyRequestOptions> => {
  const res = await apiFetch("/api/auth/login/passkey/begin", { method: "POST", body: { email } })
  if (!res.ok) {
    throw { status: res.status, message: "Failed to begin passkey login" } satisfies ApiError
  }
  const data = (await res.json()) as { publicKey: PasskeyRequestOptions }
  return data.publicKey
}

export const loginPasskeyComplete = async (
  email: string,
  credential: object
): Promise<LoginResponse> => {
  const res = await apiFetch("/api/auth/login/passkey/complete", { method: "POST", body: { email, credential } })
  if (!res.ok) {
    throw { status: res.status, message: "Passkey login failed" } satisfies ApiError
  }
  return res.json() as Promise<LoginResponse>
}

/**
 * Add a passkey to the caller's own Account (#443): the signed-in session's,
 * or — after redeeming a recovery code — the one `recoveryToken` names. Never
 * by email: a new Member's first passkey comes from an invite (#472).
 */
export const performPasskeyAdd = async (recoveryToken?: string): Promise<RegisterResponse> => {
  const headers = recoveryToken ? { Authorization: `Bearer ${recoveryToken}` } : undefined
  const begin = await apiFetch("/api/auth/passkeys/register/begin", { method: "POST", headers })
  if (!begin.ok) {
    throw { status: begin.status, message: "Failed to begin passkey registration" } satisfies ApiError
  }
  const { publicKey } = (await begin.json()) as { publicKey: PasskeyCreationOptions }
  const credential = await createPasskey(publicKey)
  const res = await apiFetch("/api/auth/passkeys/register/complete", {
    method: "POST",
    headers,
    body: { credential },
  })
  if (!res.ok) {
    throw { status: res.status, message: "Passkey registration failed" } satisfies ApiError
  }
  return res.json() as Promise<RegisterResponse>
}

// null when the browser does not report how the authenticator was attached.
export type PasskeyLoginResult = LoginResponse & {
  authenticatorAttachment: AuthenticatorAttachment | null
}

export const performPasskeyLogin = async (email: string): Promise<PasskeyLoginResult> => {
  const options = await loginPasskeyBegin(email)
  const { credential, authenticatorAttachment } = await getPasskey(options)
  const result = await loginPasskeyComplete(email, credential)
  return { ...result, authenticatorAttachment }
}

export const redeemRecoveryCode = async (
  email: string,
  code: string
): Promise<{ access_token: string }> => {
  const res = await apiFetch("/api/auth/recovery/redeem", { method: "POST", body: { email, code } })

  if (res.status === 401) {
    throw { status: 401, message: "Invalid or used recovery code" } satisfies ApiError
  }
  if (res.status === 429) {
    // Rate limiting, not a lock: per-account lockout went with password auth
    // (migration f6a7b8c9d0e1). Telling the user their account is locked sends
    // them to wait for an unlock that never comes.
    throw {
      status: 429,
      message: "Too many attempts. Please wait a minute and try again.",
    } satisfies ApiError
  }
  if (!res.ok) {
    throw { status: res.status, message: "Recovery code redemption failed" } satisfies ApiError
  }

  return res.json() as Promise<{ access_token: string }>
}
