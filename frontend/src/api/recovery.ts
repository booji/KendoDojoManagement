import { request } from "@/api/client"

export type RecoveryStatus = {
  unused_count: number
  has_set: boolean
}

export type RecoveryCodes = {
  codes: string[]
}

export const getRecoveryStatus = async (): Promise<RecoveryStatus> => {
  return request<RecoveryStatus>("/api/auth/recovery/codes/status", { errorMessage: "Failed to load recovery code status" })
}

export const generateRecoveryCodes = async (): Promise<RecoveryCodes> => {
  return request<RecoveryCodes>("/api/auth/recovery/codes/generate", { method: "POST", errorMessage: "Failed to generate recovery codes" })
}

export const regenerateRecoveryCodes = async (): Promise<RecoveryCodes> => {
  return request<RecoveryCodes>("/api/auth/recovery/codes/regenerate", { method: "POST", errorMessage: "Failed to regenerate recovery codes" })
}

export type AdminRecoveryTokenResponse = {
  token: string
}

export const generateAdminRecoveryToken = async (
  memberId: string
): Promise<AdminRecoveryTokenResponse> => {
  return request<AdminRecoveryTokenResponse>("/api/auth/recovery/admin-token", { method: "POST", body: { member_id: memberId }, errorMessage: "Failed to generate recovery token" })
}
