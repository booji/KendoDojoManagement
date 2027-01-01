import { isApiError, request } from "@/api/client"

export type PendingGradeEntry = {
  id: string
  member_id: string
  member_name: string
  grade: string
  display_name: string
  promoted_at: string
  status: string
}

export type GradeHistoryEntry = {
  id: string
  member_id: string
  grade: string
  display_name: string
  promoted_at: string
  assigned_by: string | null
  status: string
}

export type SetGradeRequest = {
  grade: string
  awarded_at?: string
}

export type SetGradeResponse = {
  id: string
  member_id: string
  grade: string
  display_name: string
  awarded_at: string
  assigned_by: string | null
  status: string
}

export type CurrentGradeResponse = {
  grade: string
  display_name: string
  awarded_at: string
}

export const ASSIGNABLE_GRADES: Array<{ value: string; label: string }> = [
  { value: "ROKKYUU", label: "Rokkyū (6-kyu)" },
  { value: "GOKYUU", label: "Gokyū (5-kyu)" },
  { value: "YONKYUU", label: "Yonkyū (4-kyu)" },
  { value: "SANKYUU", label: "Sankyū (3-kyu)" },
  { value: "NIKYUU", label: "Nikyū (2-kyu)" },
  { value: "IKKYUU", label: "Ikkyū (1-kyu)" },
  { value: "SHODAN", label: "Shodan (1-dan)" },
  { value: "NIDAN", label: "Nidan (2-dan)" },
  { value: "SANDAN", label: "Sandan (3-dan)" },
  { value: "YONDAN", label: "Yondan (4-dan)" },
  { value: "GODAN", label: "Godan (5-dan)" },
  { value: "ROKUDAN", label: "Rokudan (6-dan)" },
  { value: "NANADAN", label: "Nanadan (7-dan)" },
  { value: "HACHIDAN", label: "Hachidan (8-dan)" },
]

export const setMemberGrade = async (
  memberId: string,
  body: SetGradeRequest
): Promise<SetGradeResponse> => {
  return request<SetGradeResponse>(`/api/members/${memberId}/grades`, { method: "POST", body, errorMessage: "Failed to set grade" })
}

export const proposeGrade = async (
  memberId: string,
  body: SetGradeRequest
): Promise<SetGradeResponse> => {
  return request<SetGradeResponse>(`/api/members/${memberId}/grades/propose`, { method: "POST", body, errorMessage: "Failed to propose grade" })
}

/** Null for a Member with no confirmed Promotion, which the backend answers with a 404. */
export const getCurrentGrade = async (
  memberId: string
): Promise<CurrentGradeResponse | null> => {
  try {
    return await request<CurrentGradeResponse>(`/api/members/${memberId}/grades/current`, { errorMessage: "Failed to load current grade" })
  } catch (err) {
    if (isApiError(err) && err.status === 404) return null
    throw err
  }
}

export const approveGrade = async (
  memberId: string,
  entryId: string
): Promise<GradeHistoryEntry> => {
  return request<GradeHistoryEntry>(`/api/members/${memberId}/grades/${entryId}/approve`, { method: "POST", errorMessage: "Failed to approve grade" })
}

export const rejectGrade = async (
  memberId: string,
  entryId: string
): Promise<void> => {
  return request<void>(`/api/members/${memberId}/grades/${entryId}`, { method: "DELETE", errorMessage: "Failed to reject grade" })
}

export const listPendingGrades = async (): Promise<PendingGradeEntry[]> => {
  return request<PendingGradeEntry[]>("/api/grades/pending", { errorMessage: "Failed to load pending grades" })
}

export const getGradeHistory = async (memberId: string): Promise<GradeHistoryEntry[]> => {
  return request<GradeHistoryEntry[]>(`/api/members/${memberId}/grades`, { errorMessage: "Failed to load grade history" })
}
