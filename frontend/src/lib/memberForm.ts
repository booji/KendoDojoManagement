import type { CreateMemberRequest, MembershipStatus } from "@/api/members"

/** What an Admin types into the Add Member and Edit Member forms. */
export type MemberFormState = {
  email: string
  first_name: string
  surname: string
  display_name: string
  dob: string
  join_date: string
  membership_status: MembershipStatus
  is_coach: boolean
  is_first_aider: boolean
  emergency_contact_name: string
  emergency_contact_phone: string
}

/** The request body for either form. A blank optional field is cleared, except
 * date of birth: it is left out, because the edit form never shows the stored
 * one and a blank there means "unchanged". */
export const memberFormToRequest = ({ dob, ...form }: MemberFormState): CreateMemberRequest => ({
  ...form,
  display_name: form.display_name || null,
  emergency_contact_name: form.emergency_contact_name || null,
  emergency_contact_phone: form.emergency_contact_phone || null,
  ...(dob ? { dob } : {}),
})
