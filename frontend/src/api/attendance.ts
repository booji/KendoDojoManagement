import { apiFetch, isApiError, request } from "@/api/client"

export type AttendanceRecord = {
  id: string
  session_id: string
  member_id: string | null
  visitor_name: string | null
  checked_in_at: string
  recorded_by: string
  display_name: string | null
}

/** A record in a Member's Attendance history, with the Session it was at. */
export type MemberAttendanceRecord = AttendanceRecord & {
  session_title: string
  session_date: string
}

// Structured detail returned by POST /sessions/{id}/checkin when the
// check-in window (issue #192) rejects the attempt with a 403.
export type CheckinWindowError = {
  status: 403
  reason: "too_early" | "closed"
  boundary: string // ISO datetime — opens_at for too_early, closes_at for closed
  message: string
}

export const isCheckinWindowError = (e: unknown): e is CheckinWindowError =>
  isApiError(e) &&
  e.status === 403 &&
  "reason" in e &&
  (e.reason === "too_early" || e.reason === "closed")

export const checkIn = async (sessionId: string): Promise<AttendanceRecord> => {
  const res = await apiFetch(`/api/sessions/${sessionId}/checkin`, { method: "POST" })
  if (!res.ok) {
    const status = res.status
    if (status === 401) throw { status, message: "Not authenticated" }
    if (status === 404) throw { status, message: "Session not found" }
    if (status === 403) {
      const detail = await readDetail(res)
      if (
        typeof detail === "object" &&
        detail !== null &&
        "reason" in detail &&
        (detail.reason === "too_early" || detail.reason === "closed")
      ) {
        const { opens_at, closes_at } = detail as { opens_at?: unknown; closes_at?: unknown }
        const tooEarly = detail.reason === "too_early"
        const boundary = tooEarly ? opens_at : closes_at
        throw {
          status,
          reason: detail.reason,
          boundary: typeof boundary === "string" ? boundary : "",
          message: tooEarly ? "Check-in is not open yet" : "Check-in has closed",
        } satisfies CheckinWindowError
      }
      throw {
        status,
        message: typeof detail === "string" ? detail : "Check-in is not currently allowed",
      }
    }
    if (status === 409) {
      const detail = await readDetail(res)
      throw { status, message: typeof detail === "string" ? detail : "Session is cancelled" }
    }
    throw { status, message: "Failed to check in" }
  }
  return res.json() as Promise<AttendanceRecord>
}

// Reads the `detail` field from a JSON error body, or null if the body is
// missing or not JSON. It is a string for most errors and an object for the
// check-in-window 403, and a body can be read only once, so callers narrow it.
const readDetail = async (res: Response): Promise<unknown> => {
  try {
    const body: unknown = await res.json()
    return typeof body === "object" && body !== null && "detail" in body ? body.detail : null
  } catch {
    return null
  }
}

export const getSessionAttendance = async (sessionId: string): Promise<AttendanceRecord[]> => {
  return request<AttendanceRecord[]>(`/api/sessions/${sessionId}/attendance`, { errorMessage: "Failed to fetch attendance" })
}

export const markAttended = async (sessionId: string, memberId: string): Promise<AttendanceRecord> => {
  const res = await apiFetch(`/api/sessions/${sessionId}/attendance`, { method: "POST", body: { member_id: memberId } })
  if (!res.ok) {
    const status = res.status
    if (status === 404) throw { status, message: "Session or member not found" }
    if (status === 409) throw { status, message: "Member already marked attended" }
    throw { status, message: "Failed to mark member attended" }
  }
  return res.json() as Promise<AttendanceRecord>
}

export const removeAttendance = async (sessionId: string, memberId: string): Promise<void> => {
  return request<void>(`/api/sessions/${sessionId}/attendance/${memberId}`, { method: "DELETE", errorMessage: "Failed to remove attendance" })
}

export const addVisitor = async (sessionId: string, visitorName: string): Promise<AttendanceRecord> => {
  return request<AttendanceRecord>(`/api/sessions/${sessionId}/visitors`, { method: "POST", body: { visitor_name: visitorName }, errorMessage: "Failed to add visitor" })
}

export const getMemberAttendanceHistory = async (memberId: string): Promise<MemberAttendanceRecord[]> => {
  return request<MemberAttendanceRecord[]>(`/api/members/${memberId}/attendance`, { errorMessage: "Failed to fetch attendance history" })
}
