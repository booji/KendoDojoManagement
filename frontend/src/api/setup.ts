import { apiFetch, throwApiError } from "@/api/client"
import { createPasskey } from "@/lib/passkeyCeremony"

import type { AccountClaims, ApiError } from "@/api/auth"
import type { PasskeyCreationOptions } from "@/lib/passkeyCeremony"

/**
 * Returns true if the instance has no Accounts yet (setup available),
 * false if setup is already completed.
 */
export const checkSetupAvailable = async (): Promise<boolean> => {
  const res = await apiFetch("/api/setup")
  if (res.status === 200) return true
  if (res.status === 404) return false
  throw { status: res.status, message: "Failed to check setup status" } satisfies ApiError
}

/**
 * Runs the full passkey registration ceremony against /api/setup/passkey/begin
 * and /api/setup/passkey/complete, returning AccountClaims for the new admin.
 *
 * The claim names the first admin as well as their email: it creates their
 * Member and Account together (#432), so there is no sign-in without a kendoka.
 *
 * Both calls carry the setup token the operator provisioned before first boot
 * (ADR-0003); without it the backend answers 401 "Invalid setup token", which
 * is surfaced to the user rather than replaced with a generic message.
 */
export type SetupClaimant = {
  email: string
  first_name: string
  surname: string
}

export const performSetupPasskeyRegistration = async (
  claimant: SetupClaimant,
  setupToken: string,
): Promise<AccountClaims> => {
  const { email } = claimant
  const headers = { "X-Setup-Token": setupToken }

  // Begin
  const beginRes = await apiFetch("/api/setup/passkey/begin", { method: "POST", body: claimant, headers })
  if (!beginRes.ok) {
    await throwApiError(beginRes, "Failed to begin setup passkey registration")
  }
  const { publicKey } = (await beginRes.json()) as { publicKey: PasskeyCreationOptions }

  const credential = await createPasskey(publicKey)

  // Complete
  const completeRes = await apiFetch("/api/setup/passkey/complete", { method: "POST", body: { email, credential }, headers })
  if (!completeRes.ok) {
    await throwApiError(completeRes, "Setup passkey registration failed")
  }
  return completeRes.json() as Promise<AccountClaims>
}
