import { apiFetch, throwApiError } from "@/api/client"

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
  const res = await apiFetch(query ? `${path}?${query}` : path)
  if (res.status === 401 || res.status === 403) await throwApiError(res, "Not authorized")
  if (!res.ok) await throwApiError(res, "Failed to load federations")
  return res.json() as Promise<FederationResponse[]>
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
  const res = await apiFetch(`/api/federations`, { method: "POST", body: body })
  if (res.status === 401 || res.status === 403) await throwApiError(res, "Not authorized")
  if (res.status === 409) await throwApiError(res, "A federation with this name already exists")
  if (!res.ok) await throwApiError(res, "Failed to create federation")
  return res.json() as Promise<FederationResponse>
}

export const updateFederation = async (
  id: string,
  body: FederationUpdateRequest
): Promise<FederationResponse> => {
  const res = await apiFetch(`/api/federations/${id}`, { method: "PUT", body: body })
  if (res.status === 401 || res.status === 403) await throwApiError(res, "Not authorized")
  if (res.status === 404) await throwApiError(res, "Federation not found")
  if (!res.ok) await throwApiError(res, "Failed to update federation")
  return res.json() as Promise<FederationResponse>
}

export const deactivateFederation = async (id: string): Promise<FederationResponse> => {
  const res = await apiFetch(`/api/federations/${id}`, { method: "DELETE" })
  if (res.status === 401 || res.status === 403) await throwApiError(res, "Not authorized")
  if (res.status === 404) await throwApiError(res, "Federation not found")
  if (!res.ok) await throwApiError(res, "Failed to deactivate federation")
  return res.json() as Promise<FederationResponse>
}

// ── Self-service (member's own profile) ───────────────────────────────────────

export const getMyFederations = async (): Promise<MemberFederationResponse[]> => {
  const res = await apiFetch(`/api/accounts/me/federations`)
  if (res.status === 401 || res.status === 403) await throwApiError(res, "Not authorized")
  if (!res.ok) await throwApiError(res, "Failed to load federation memberships")
  return res.json() as Promise<MemberFederationResponse[]>
}

export const addMyFederation = async (
  body: MemberFederationCreateRequest
): Promise<MemberFederationResponse> => {
  const res = await apiFetch(`/api/accounts/me/federations`, { method: "POST", body: body })
  if (res.status === 401 || res.status === 403) await throwApiError(res, "Not authorized")
  if (res.status === 409) await throwApiError(res, "Already a member of this federation")
  if (!res.ok) await throwApiError(res, "Failed to add federation membership")
  return res.json() as Promise<MemberFederationResponse>
}

export const updateMyFederation = async (
  mfId: string,
  body: MemberFederationUpdateRequest
): Promise<MemberFederationResponse> => {
  const res = await apiFetch(`/api/accounts/me/federations/${mfId}`, { method: "PUT", body: body })
  if (res.status === 401 || res.status === 403) await throwApiError(res, "Not authorized")
  if (res.status === 404) await throwApiError(res, "Federation membership not found")
  if (!res.ok) await throwApiError(res, "Failed to update federation membership")
  return res.json() as Promise<MemberFederationResponse>
}

export const deleteMyFederation = async (mfId: string): Promise<void> => {
  const res = await apiFetch(`/api/accounts/me/federations/${mfId}`, { method: "DELETE" })
  if (res.status === 401 || res.status === 403) await throwApiError(res, "Not authorized")
  if (res.status === 404) await throwApiError(res, "Federation membership not found")
  if (!res.ok) await throwApiError(res, "Failed to remove federation membership")
}

// ── Admin (managing any member) ───────────────────────────────────────────────

export const getMemberFederations = async (
  memberId: string
): Promise<MemberFederationResponse[]> => {
  const res = await apiFetch(`/api/members/${memberId}/federations`)
  if (res.status === 401 || res.status === 403) await throwApiError(res, "Not authorized")
  if (res.status === 404) await throwApiError(res, "Member not found")
  if (!res.ok) await throwApiError(res, "Failed to load federation memberships")
  return res.json() as Promise<MemberFederationResponse[]>
}

export const addMemberFederation = async (
  memberId: string,
  body: MemberFederationCreateRequest
): Promise<MemberFederationResponse> => {
  const res = await apiFetch(`/api/members/${memberId}/federations`, { method: "POST", body: body })
  if (res.status === 401 || res.status === 403) await throwApiError(res, "Not authorized")
  if (res.status === 404) await throwApiError(res, "Member not found")
  if (res.status === 409) await throwApiError(res, "Already a member of this federation")
  if (!res.ok) await throwApiError(res, "Failed to add federation membership")
  return res.json() as Promise<MemberFederationResponse>
}

export const updateMemberFederation = async (
  memberId: string,
  mfId: string,
  body: MemberFederationUpdateRequest
): Promise<MemberFederationResponse> => {
  const res = await apiFetch(`/api/members/${memberId}/federations/${mfId}`, { method: "PUT", body: body })
  if (res.status === 401 || res.status === 403) await throwApiError(res, "Not authorized")
  if (res.status === 404) await throwApiError(res, "Federation membership not found")
  if (!res.ok) await throwApiError(res, "Failed to update federation membership")
  return res.json() as Promise<MemberFederationResponse>
}

export const deleteMemberFederation = async (memberId: string, mfId: string): Promise<void> => {
  const res = await apiFetch(`/api/members/${memberId}/federations/${mfId}`, { method: "DELETE" })
  if (res.status === 401 || res.status === 403) await throwApiError(res, "Not authorized")
  if (res.status === 404) await throwApiError(res, "Federation membership not found")
  if (!res.ok) await throwApiError(res, "Failed to remove federation membership")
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
