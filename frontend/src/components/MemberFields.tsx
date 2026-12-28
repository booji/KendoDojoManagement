import { MEMBERSHIP_STATUSES } from "@/api/members"
import type { MembershipStatus } from "@/api/members"
import type { MemberFormState } from "@/lib/memberForm"
import { Checkbox } from "@/components/ui/checkbox"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"

export type MemberFieldsProps = {
  mode: "add" | "edit"
  form: MemberFormState
  onChange: <K extends keyof MemberFormState>(key: K, value: MemberFormState[K]) => void
}

/** The fields of the Add Member and Edit Member forms. The caller owns the
 * `<form>`, its error and its buttons. */
const MemberFields = ({ mode, form, onChange }: MemberFieldsProps) => {
  const isEdit = mode === "edit"
  // A new Member is never created archived.
  const statuses = isEdit
    ? MEMBERSHIP_STATUSES
    : MEMBERSHIP_STATUSES.filter(({ value }) => value !== "archived")

  return (
    <>
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
        <div className="space-y-1">
          <Label htmlFor="member_first_name">First name *</Label>
          <Input
            id="member_first_name"
            value={form.first_name}
            onChange={(e) => onChange("first_name", e.target.value)}
            required
            aria-required="true"
            placeholder="Jane"
          />
        </div>

        <div className="space-y-1">
          <Label htmlFor="member_surname">Surname *</Label>
          <Input
            id="member_surname"
            value={form.surname}
            onChange={(e) => onChange("surname", e.target.value)}
            required
            aria-required="true"
            placeholder="Smith"
          />
        </div>

        <div className="space-y-1 sm:col-span-2">
          <Label htmlFor="member_display_name">Display name</Label>
          <Input
            id="member_display_name"
            value={form.display_name}
            onChange={(e) => onChange("display_name", e.target.value)}
            placeholder="Optional — overrides first name + surname in lists"
          />
        </div>

        <div className="space-y-1">
          <Label htmlFor="member_email">Email *</Label>
          <Input
            id="member_email"
            type="email"
            value={form.email}
            onChange={(e) => onChange("email", e.target.value)}
            required
            aria-required="true"
            aria-describedby={isEdit ? "member_email_help" : undefined}
            placeholder="jane@example.com"
          />
          {isEdit && (
            <p id="member_email_help" className="text-xs text-muted-foreground">
              Also the address this member signs in with, if they have an account.
              Changing it changes their sign-in.
            </p>
          )}
        </div>

        <div className="space-y-1">
          <Label htmlFor="member_dob">Date of birth</Label>
          <Input
            id="member_dob"
            type="date"
            value={form.dob}
            onChange={(e) => onChange("dob", e.target.value)}
            aria-describedby={isEdit ? "member_dob_help" : undefined}
          />
          {isEdit && (
            <p id="member_dob_help" className="text-xs text-muted-foreground">
              Leave blank to keep the current date of birth.
            </p>
          )}
        </div>

        <div className="space-y-1">
          <Label htmlFor="member_join_date">Join date *</Label>
          <Input
            id="member_join_date"
            type="date"
            value={form.join_date}
            onChange={(e) => onChange("join_date", e.target.value)}
            required
            aria-required="true"
          />
        </div>

        <div className="space-y-1">
          <Label htmlFor="member_status_trigger">Status</Label>
          <Select
            items={statuses}
            value={form.membership_status}
            onValueChange={(v) => onChange("membership_status", v as MembershipStatus)}
          >
            <SelectTrigger id="member_status_trigger" className="w-full" aria-label="Membership status">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {statuses.map(({ value, label }) => (
                <SelectItem key={value} value={value}>
                  {label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>

        <div className="space-y-1">
          <Label htmlFor="member_ec_name">Emergency contact name</Label>
          <Input
            id="member_ec_name"
            value={form.emergency_contact_name}
            onChange={(e) => onChange("emergency_contact_name", e.target.value)}
            placeholder="Optional"
          />
        </div>

        <div className="space-y-1">
          <Label htmlFor="member_ec_phone">Emergency contact phone</Label>
          <Input
            id="member_ec_phone"
            type="tel"
            value={form.emergency_contact_phone}
            onChange={(e) => onChange("emergency_contact_phone", e.target.value)}
            placeholder="Optional"
          />
        </div>
      </div>

      <div className="flex flex-col gap-2">
        <label className="flex items-center gap-2 text-sm cursor-pointer">
          <Checkbox
            checked={form.is_coach}
            onCheckedChange={(checked) => onChange("is_coach", checked)}
            aria-label="Is coach"
          />
          Coach
        </label>
        <label className="flex items-center gap-2 text-sm cursor-pointer">
          <Checkbox
            checked={form.is_first_aider}
            onCheckedChange={(checked) => onChange("is_first_aider", checked)}
            aria-label="Is first aider"
          />
          First Aider
        </label>
      </div>
    </>
  )
}

export default MemberFields
