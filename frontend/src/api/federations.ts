import { request } from "@/api/client"

// ── Types ─────────────────────────────────────────────────────────────────────

export type FederationResponse = {
  id: string
  name: string
  abbreviation: string | null
  iso_code: string | null
  website: string | null
  continental_grouping: string | null
  type: string | null
  is_pinned: boolean
  is_active: boolean
}

export type RenewalStatus = "expiring_soon" | "expired" | null

export type MemberFederationResponse = {
  id: string
  member_id: string
  federation_id: string
  federation_name: string
  member_number: string
  renewal_date: string | null
  renewal_status: RenewalStatus
}

export type MemberFederationCreateRequest = {
  federation_id: string
  member_number: string
  renewal_date?: string
}

export type MemberFederationUpdateRequest = {
  member_number?: string
  renewal_date?: string | null
}

// ── Helpers ───────────────────────────────────────────────────────────────────

export type FederationCreateRequest = {
  name: string
  abbreviation?: string | null
  iso_code?: string | null
  website?: string | null
  continental_grouping?: string | null
  type?: string | null
  is_pinned?: boolean
  is_active?: boolean
}

export type FederationUpdateRequest = Partial<FederationCreateRequest>

// ── Federation catalogue ──────────────────────────────────────────────────────

type FederationFilters = {
  search?: string
  type?: string
  continental_grouping?: string
}

const fetchFederations = async (
  path: string,
  filters: FederationFilters = {}
): Promise<FederationResponse[]> => {
  const qs = new URLSearchParams()
  if (filters.search) qs.set("search", filters.search)
  if (filters.type) qs.set("type", filters.type)
  if (filters.continental_grouping) qs.set("continental_grouping", filters.continental_grouping)
  const query = qs.toString()
  return request<FederationResponse[]>(query ? `${path}?${query}` : path, { errorMessage: "Failed to load federations" })
}

/** The active federations: the ones a new membership can be with. */
export const listFederations = (filters?: FederationFilters): Promise<FederationResponse[]> =>
  fetchFederations("/api/federations", filters)

/** Every federation, inactive ones included. Admin only. */
export const listFederationCatalogue = (
  filters?: FederationFilters
): Promise<FederationResponse[]> => fetchFederations("/api/federations/catalogue", filters)

export const createFederation = async (
  body: FederationCreateRequest
): Promise<FederationResponse> => {
  return request<FederationResponse>(`/api/federations`, { method: "POST", body, errorMessage: "Failed to create federation" })
}

export const updateFederation = async (
  id: string,
  body: FederationUpdateRequest
): Promise<FederationResponse> => {
  return request<FederationResponse>(`/api/federations/${id}`, { method: "PUT", body, errorMessage: "Failed to update federation" })
}

export const deactivateFederation = async (id: string): Promise<FederationResponse> => {
  return request<FederationResponse>(`/api/federations/${id}`, { method: "DELETE", errorMessage: "Failed to deactivate federation" })
}

// ── Self-service (member's own profile) ───────────────────────────────────────

export const getMyFederations = async (): Promise<MemberFederationResponse[]> => {
  return request<MemberFederationResponse[]>(`/api/accounts/me/federations`, { errorMessage: "Failed to load federation memberships" })
}

export const addMyFederation = async (
  body: MemberFederationCreateRequest
): Promise<MemberFederationResponse> => {
  return request<MemberFederationResponse>(`/api/accounts/me/federations`, { method: "POST", body, errorMessage: "Failed to add federation membership" })
}

export const updateMyFederation = async (
  mfId: string,
  body: MemberFederationUpdateRequest
): Promise<MemberFederationResponse> => {
  return request<MemberFederationResponse>(`/api/accounts/me/federations/${mfId}`, { method: "PUT", body, errorMessage: "Failed to update federation membership" })
}

export const deleteMyFederation = async (mfId: string): Promise<void> => {
  return request<void>(`/api/accounts/me/federations/${mfId}`, { method: "DELETE", errorMessage: "Failed to remove federation membership" })
}

// ── Admin (managing any member) ───────────────────────────────────────────────

export const getMemberFederations = async (
  memberId: string
): Promise<MemberFederationResponse[]> => {
  return request<MemberFederationResponse[]>(`/api/members/${memberId}/federations`, { errorMessage: "Failed to load federation memberships" })
}

export const addMemberFederation = async (
  memberId: string,
  body: MemberFederationCreateRequest
): Promise<MemberFederationResponse> => {
  return request<MemberFederationResponse>(`/api/members/${memberId}/federations`, { method: "POST", body, errorMessage: "Failed to add federation membership" })
}

export const updateMemberFederation = async (
  memberId: string,
  mfId: string,
  body: MemberFederationUpdateRequest
): Promise<MemberFederationResponse> => {
  return request<MemberFederationResponse>(`/api/members/${memberId}/federations/${mfId}`, { method: "PUT", body, errorMessage: "Failed to update federation membership" })
}

export const deleteMemberFederation = async (memberId: string, mfId: string): Promise<void> => {
  return request<void>(`/api/members/${memberId}/federations/${mfId}`, { method: "DELETE", errorMessage: "Failed to remove federation membership" })
}

// ── Federation Membership store ───────────────────────────────────────────────

/**
 * The four operations a Federation Membership card performs, independent of
 * whose memberships it is showing.
 *
 * Two adapters satisfy it: `myFederationMemberships` for a Member managing
 * their own, and `memberFederationMemberships(id)` for an Admin managing
 * someone else's. The card knows only this shape, so neither view can drift
 * from the other again.
 */
export type FederationMembershipStore = {
  list: () => Promise<MemberFederationResponse[]>
  add: (body: MemberFederationCreateRequest) => Promise<MemberFederationResponse>
  update: (
    mfId: string,
    body: MemberFederationUpdateRequest
  ) => Promise<MemberFederationResponse>
  remove: (mfId: string) => Promise<void>
}

export const myFederationMemberships: FederationMembershipStore = {
  list: getMyFederations,
  add: addMyFederation,
  update: updateMyFederation,
  remove: deleteMyFederation,
}

export const memberFederationMemberships = (
  memberId: string
): FederationMembershipStore => ({
  list: () => getMemberFederations(memberId),
  add: (body) => addMemberFederation(memberId, body),
  update: (mfId, body) => updateMemberFederation(memberId, mfId, body),
  remove: (mfId) => deleteMemberFederation(memberId, mfId),
})
