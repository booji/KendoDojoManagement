import { request } from "@/api/client"

export type PasskeyRecord = {
  id: string
  label: string
  aaguid: string | null
  created_at: string
  last_used_at: string | null
}

export const listPasskeys = async (): Promise<PasskeyRecord[]> => {
  return request<PasskeyRecord[]>("/api/auth/passkeys", { errorMessage: "Failed to load passkeys" })
}

export const renamePasskey = async (id: string, label: string): Promise<PasskeyRecord> => {
  return request<PasskeyRecord>(`/api/auth/passkeys/${id}`, { method: "PATCH", body: { label }, errorMessage: "Failed to rename passkey" })
}

export type SecurityStatus = {
  passkey_count: number
}

export const getSecurityStatus = async (): Promise<SecurityStatus> => {
  return request<SecurityStatus>("/api/auth/security-status", { errorMessage: "Failed to load security status" })
}

export const deletePasskey = async (id: string): Promise<void> => {
  return request<void>(`/api/auth/passkeys/${id}`, { method: "DELETE", errorMessage: "Failed to delete passkey" })
}
