/**
 * The browser's side of a passkey ceremony (#714): turns the options a "begin"
 * endpoint sent into a call on the authenticator, and the answer into the JSON
 * its "complete" endpoint expects. Makes no request itself.
 */

import type { ApiError } from "@/api/client"

const base64urlToBuffer = (base64url: string): ArrayBuffer => {
  const base64 = base64url.replace(/-/g, "+").replace(/_/g, "/")
  const padded = base64.padEnd(base64.length + (4 - (base64.length % 4)) % 4, "=")
  const binary = atob(padded)
  const buffer = new ArrayBuffer(binary.length)
  const bytes = new Uint8Array(buffer)
  for (let i = 0; i < binary.length; i++) {
    bytes[i] = binary.charCodeAt(i)
  }
  return buffer
}

const bufferToBase64url = (buffer: ArrayBuffer): string => {
  const bytes = new Uint8Array(buffer)
  let binary = ""
  for (const byte of bytes) {
    binary += String.fromCharCode(byte)
  }
  return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=/g, "")
}

export type PasskeyCreationOptions = {
  challenge: string
  user: { id: string; name: string; displayName: string }
  rp: { name: string; id?: string }
  pubKeyCredParams?: PublicKeyCredentialParameters[]
  timeout?: number
  attestation?: AttestationConveyancePreference
  excludeCredentials?: Array<{ id: string; type: string; transports?: AuthenticatorTransport[] }>
  authenticatorSelection?: AuthenticatorSelectionCriteria
}

export type PasskeyRequestOptions = {
  challenge: string
  timeout?: number
  rpId?: string
  allowCredentials?: Array<{ id: string; type: string; transports?: AuthenticatorTransport[] }>
  userVerification?: UserVerificationRequirement
}

// Every registration "begin" endpoint now requires a discoverable (resident) credential
// (authenticatorSelection: { residentKey: "required", userVerification: "required" }, see
// issue #267), which introduces authenticator failure modes that were previously
// impossible. Browsers report these as a DOMException on navigator.credentials.create;
// this table maps the ones worth explaining to a message that tells the user what to do
// about it. Anything not listed (including a bare cancel with no name we recognise) falls
// back to a generic message, except a fault of the site's: see isAboutTheSite.
//
// NotAllowedError deliberately stays neutral: it fires both when the user cancels and
// when verification fails, and per #239/#255/#267 the passkey flows must never let an
// error message reveal whether an account exists.
const PASSKEY_CREATION_ERROR_MESSAGES: Partial<Record<string, string>> = {
  ConstraintError:
    "Your security key's passkey storage is full. Remove an unused passkey from the device (or use a different one) and try again.",
  UnknownError:
    "Your security key couldn't create a passkey — it may be full. Remove an unused passkey from the device (or use a different one) and try again.",
  NotSupportedError:
    "This device doesn't support the security features passkeys now require. Try a different security key, or use your phone or computer's built-in passkey manager.",
  NotAllowedError:
    "Passkey creation didn't complete. If your device has a PIN or biometric unlock, make sure to confirm it, then try again.",
  // Neutral by necessity, like NotAllowedError above. The obvious wording
  // ("this device already has a passkey for this account") states that the
  // account exists, which is precisely the disclosure #239/#255/#267 exist to
  // prevent — an attacker who can provoke this error would be reading an
  // account-existence oracle straight out of the UI. Describe the device
  // state, never the account.
  InvalidStateError:
    "This device can't add another passkey for this sign-in. Try a different security key or device.",
}

// The site's address does not match WEBAUTHN_RP_ID, or Chrome does not trust its
// certificate, which it reports as a NotAllowedError that only the text tells
// from a cancel. The browser's own message names the cause, which is what an
// operator needs on a fresh install, and says nothing of any account.
const isAboutTheSite = (err: DOMException): boolean =>
  (err.name === "SecurityError" && err.message !== "") || /certificate/i.test(err.message)

const describePasskeyCreationError = (err: unknown): string => {
  if (err instanceof DOMException) {
    if (isAboutTheSite(err)) return err.message
    const known = PASSKEY_CREATION_ERROR_MESSAGES[err.name]
    if (known !== undefined) return known
  }
  return "Passkey registration failed"
}

/**
 * Create a passkey from a "begin" endpoint's options, as the JSON body its
 * "complete" endpoint expects. Every flow that adds one comes through here:
 * self-service, after recovery, redeeming an invite and the
 * First-registered Admin's claim. Throws an ApiError whose message can be
 * shown to the user.
 */
export const createPasskey = async (
  options: PasskeyCreationOptions
): Promise<object> => {
  const publicKey: PublicKeyCredentialCreationOptions = {
    challenge: base64urlToBuffer(options.challenge),
    rp: options.rp,
    user: {
      id: base64urlToBuffer(options.user.id),
      name: options.user.name,
      displayName: options.user.displayName,
    },
    pubKeyCredParams: options.pubKeyCredParams ?? [{ type: "public-key", alg: -7 }],
    ...(options.timeout !== undefined && { timeout: options.timeout }),
    ...(options.attestation !== undefined && { attestation: options.attestation }),
    ...(options.authenticatorSelection !== undefined && {
      authenticatorSelection: options.authenticatorSelection,
    }),
    ...(options.excludeCredentials !== undefined && {
      excludeCredentials: options.excludeCredentials.map((c) => ({
        id: base64urlToBuffer(c.id),
        type: c.type as PublicKeyCredentialType,
        ...(c.transports !== undefined && { transports: c.transports }),
      })),
    }),
  }

  let credential: Credential | null
  try {
    credential = await navigator.credentials.create({ publicKey })
  } catch (err) {
    throw { status: 0, message: describePasskeyCreationError(err) } satisfies ApiError
  }
  if (credential === null) {
    throw { status: 0, message: "No credential returned from authenticator" } satisfies ApiError
  }

  const cred = credential as PublicKeyCredential
  const response = cred.response as AuthenticatorAttestationResponse
  return {
    id: cred.id,
    rawId: bufferToBase64url(cred.rawId),
    response: {
      clientDataJSON: bufferToBase64url(response.clientDataJSON),
      attestationObject: bufferToBase64url(response.attestationObject),
    },
    type: cred.type,
  }
}

/**
 * Have a passkey sign a "begin" endpoint's challenge, as the JSON body its
 * "complete" endpoint expects. Unlike createPasskey, what the browser throws
 * is passed on as it is.
 *
 * `authenticatorAttachment` is null when the browser does not report how the
 * authenticator was attached.
 */
export const getPasskey = async (
  options: PasskeyRequestOptions
): Promise<{
  credential: object
  authenticatorAttachment: AuthenticatorAttachment | null
}> => {
  const publicKey: PublicKeyCredentialRequestOptions = {
    ...options,
    challenge: base64urlToBuffer(options.challenge),
    allowCredentials: options.allowCredentials?.map((c) => ({
      ...c,
      id: base64urlToBuffer(c.id),
      type: c.type as PublicKeyCredentialType,
    })),
  }

  const credential = await navigator.credentials.get({ publicKey })
  if (credential === null) {
    throw { status: 0, message: "No credential returned from authenticator" } satisfies ApiError
  }

  const cred = credential as PublicKeyCredential
  const response = cred.response as AuthenticatorAssertionResponse
  const signedIn = {
    id: cred.id,
    rawId: bufferToBase64url(cred.rawId),
    response: {
      clientDataJSON: bufferToBase64url(response.clientDataJSON),
      authenticatorData: bufferToBase64url(response.authenticatorData),
      signature: bufferToBase64url(response.signature),
    },
    type: cred.type,
  }

  return {
    credential: signedIn,
    authenticatorAttachment: (cred.authenticatorAttachment ?? null) as AuthenticatorAttachment | null,
  }
}
