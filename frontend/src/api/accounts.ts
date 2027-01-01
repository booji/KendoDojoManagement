import { isApiError, request } from "@/api/client"

import type { MemberResponse } from "@/api/members"

export type MyMemberUpdateRequest = {
  first_name?: string
  surname?: string
  display_name?: string | null
  dob?: string
  emergency_contact_name?: string | null
  emergency_contact_phone?: string | null
}

/** The caller's own Member, or null if their Account has none. */
export const getMyMember = async (): Promise<MemberResponse | null> => {
  try {
    return await request<MemberResponse>("/api/accounts/me/member", { errorMessage: "Failed to load your details" })
  } catch (err) {
    if (isApiError(err) && err.status === 404) return null
    throw err
  }
}

export const updateMyMember = async (data: MyMemberUpdateRequest): Promise<MemberResponse> => {
  return request<MemberResponse>("/api/accounts/me/member", { method: "PUT", body: data, errorMessage: "Failed to save your details" })
}
