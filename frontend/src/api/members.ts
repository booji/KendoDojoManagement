import { request } from "@/api/client"

export type MembershipStatus = "active" | "inactive" | "suspended" | "archived"

/** Every Membership Status with its label, in display order. */
export const MEMBERSHIP_STATUSES: readonly { value: MembershipStatus; label: string }[] = [
  { value: "active", label: "Active" },
  { value: "inactive", label: "Inactive" },
  { value: "suspended", label: "Suspended" },
  { value: "archived", label: "Archived" },
]

export type MemberResponse = {
  id: string
  email: string
  first_name: string
  surname: string
  display_name: string | null
  dob: string | null
  join_date: string
  membership_status: MembershipStatus
  is_coach: boolean
  is_first_aider: boolean
  emergency_contact_name: string | null
  emergency_contact_phone: string | null
  anonymised_at: string | null
  anonymised_by: string | null
}

export type CreateMemberRequest = {
  email: string
  first_name: string
  surname: string
  display_name?: string | null
  dob?: string
  join_date: string
  membership_status?: MembershipStatus
  is_coach?: boolean
  is_first_aider?: boolean
  emergency_contact_name?: string | null
  emergency_contact_phone?: string | null
}

export type UpdateMemberRequest = {
  email?: string
  first_name?: string
  surname?: string
  display_name?: string | null
  dob?: string
  join_date?: string
  membership_status?: MembershipStatus
  is_coach?: boolean
  is_first_aider?: boolean
  emergency_contact_name?: string | null
  emergency_contact_phone?: string | null
}

/** A row of GET /api/members: the Member plus their current Grade's display
 * name, null for a Member with no confirmed Promotion. */
export type MemberListItem = MemberResponse & { current_grade_name: string | null }

export type ListMembersParams = {
  status?: MembershipStatus
  search?: string
}

export const listMembers = async (
  params?: ListMembersParams
): Promise<MemberListItem[]> => {
  const url = new URL("/api/members", window.location.origin)
  if (params?.status !== undefined) url.searchParams.set("status", params.status)
  if (params?.search !== undefined) url.searchParams.set("search", params.search)

  return request<MemberListItem[]>(url.toString(), { errorMessage: "Failed to load members" })
}

export const getMember = async (id: string): Promise<MemberResponse> => {
  return request<MemberResponse>(`/api/members/${id}`, { errorMessage: "Failed to load member" })
}

export const createMember = async (
  data: CreateMemberRequest
): Promise<MemberResponse> => {
  return request<MemberResponse>("/api/members", { method: "POST", body: data, errorMessage: "Failed to create member" })
}

export const updateMember = async (
  id: string,
  data: UpdateMemberRequest
): Promise<MemberResponse> => {
  return request<MemberResponse>(`/api/members/${id}`, { method: "PUT", body: data, errorMessage: "Failed to update member" })
}

export const eraseMember = async (id: string): Promise<MemberResponse> => {
  return request<MemberResponse>(`/api/members/${id}/erase`, { method: "POST", errorMessage: "Failed to erase member" })
}

export const formatMemberName = (member: Pick<MemberResponse, "display_name" | "first_name" | "surname">): string =>
  member.display_name ?? `${member.first_name} ${member.surname}`
