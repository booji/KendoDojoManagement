import { useEffect, useMemo, useState } from "react"
import { useParams, useNavigate } from "react-router-dom"
import {
  getMember,
  updateMember,
  eraseMember,
  formatMemberName,
} from "@/api/members"
import type { MemberResponse } from "@/api/members"
import { getMe } from "@/api/auth"
import type { AccountClaims } from "@/api/auth"
import { errorMessage } from "@/api/client"
import { formatMemberDate } from "@/lib/date"
import { memberFormToRequest } from "@/lib/memberForm"
import type { MemberFormState } from "@/lib/memberForm"
import { memberFederationMemberships } from "@/api/federations"
import ConfirmDialog from "@/components/ConfirmDialog"
import CopyButton from "@/components/CopyButton"
import AttendanceHistoryCard from "@/components/AttendanceHistoryCard"
import FederationMembershipsCard from "@/components/FederationMembershipsCard"
import GradeCard from "@/components/GradeCard"
import { RoleBadges, StatusBadge } from "@/components/MemberBadges"
import MemberFields from "@/components/MemberFields"
import type { MemberFieldsProps } from "@/components/MemberFields"
import { Button } from "@/components/ui/button"
import { Notice } from "@/components/ui/notice"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import { Skeleton } from "@/components/ui/skeleton"
import { PageHeader } from "@/components/ui/page-header"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogFooter,
  DialogDescription,
} from "@/components/ui/dialog"
import { ErrorText } from "@/components/ui/error-text"
import { ArrowLeftIcon, PencilIcon, Trash2Icon } from "lucide-react"
import { generateAdminRecoveryToken } from "@/api/recovery"

// ── Read-only field ───────────────────────────────────────────────────────────

const Field = ({ label, value }: { label: string; value: string | null | boolean }) => {
  const display =
    value === null || value === undefined
      ? "—"
      : typeof value === "boolean"
        ? value ? "Yes" : "No"
        : value

  return (
    <div className="space-y-0.5">
      <p className="text-xs font-medium text-muted-foreground uppercase tracking-wider">
        {label}
      </p>
      <p className="text-sm">{display as string}</p>
    </div>
  )
}

// ── Edit form ─────────────────────────────────────────────────────────────────

const memberToForm = (m: MemberResponse): MemberFormState => ({
  email: m.email,
  first_name: m.first_name,
  surname: m.surname,
  display_name: m.display_name ?? "",
  dob: "",
  join_date: m.join_date,
  membership_status: m.membership_status,
  is_coach: m.is_coach,
  is_first_aider: m.is_first_aider,
  emergency_contact_name: m.emergency_contact_name ?? "",
  emergency_contact_phone: m.emergency_contact_phone ?? "",
})

type EditFormProps = {
  form: MemberFormState
  saving: boolean
  error: string | null
  onSubmit: (e: React.FormEvent) => void
  onChange: MemberFieldsProps["onChange"]
  onCancel: () => void
}

const EditForm = ({ form, saving, error, onSubmit, onChange, onCancel }: EditFormProps) => (
  <form onSubmit={onSubmit} className="space-y-4" aria-label="Edit member form">
    <MemberFields mode="edit" form={form} onChange={onChange} />

    <ErrorText>{error}</ErrorText>

    <div className="flex flex-col-reverse sm:flex-row gap-2 sm:justify-end pt-2">
      <Button
        type="button"
        variant="outline"
        onClick={onCancel}
        disabled={saving}
        aria-label="Cancel editing"
      >
        Cancel
      </Button>
      <Button
        type="submit"
        disabled={saving}
        aria-label="Save changes"
      >
        {saving ? "Saving…" : "Save changes"}
      </Button>
    </div>
  </form>
)

// ── Recovery token card ───────────────────────────────────────────────────────

type RecoveryTokenCardProps = {
  memberId: string
  memberName: string
}

const RecoveryTokenCard = ({ memberId, memberName }: RecoveryTokenCardProps) => {
  const [confirmOpen, setConfirmOpen] = useState(false)
  const [tokenOpen, setTokenOpen] = useState(false)
  const [token, setToken] = useState<string | null>(null)

  const handleConfirm = async () => {
    const result = await generateAdminRecoveryToken(memberId)
    setToken(result.token)
    setTokenOpen(true)
  }

  const handleTokenClose = () => {
    setTokenOpen(false)
    setToken(null)
  }

  return (
    <>
      <Card>
        <CardHeader>
          <CardTitle>Account Recovery</CardTitle>
        </CardHeader>
        <CardContent className="space-y-3">
          <p className="text-sm text-muted-foreground">
            Generate a one-time recovery token to give to {memberName} if they are locked out of their account.
          </p>
          <Button
            variant="outline"
            size="sm"
            onClick={() => setConfirmOpen(true)}
            aria-label={`Generate recovery token for ${memberName}`}
          >
            Generate recovery token
          </Button>
        </CardContent>
      </Card>

      <ConfirmDialog
        open={confirmOpen}
        onClose={() => setConfirmOpen(false)}
        title="Generate recovery token?"
        description={`This will create a one-time recovery token for ${memberName}. The token will only be shown once — share it with the member in person.`}
        actionLabel="Generate token"
        busyLabel="Generating…"
        errorFallback="Failed to generate recovery token"
        onConfirm={handleConfirm}
      />

      <Dialog open={tokenOpen} onOpenChange={(o) => { if (!o) handleTokenClose() }}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Recovery token</DialogTitle>
            <DialogDescription>
              This token will not be shown again. Share it with the member in person.
            </DialogDescription>
          </DialogHeader>
          <div className="space-y-3 py-2">
            <div className="rounded-md bg-muted px-4 py-3 font-mono text-sm break-all select-all" aria-label="Recovery token">
              {token}
            </div>
            {token !== null && (
              <CopyButton
                value={token}
                label="Copy token to clipboard"
                className="w-full sm:w-auto"
              />
            )}
            <Notice role="note">
              Warning: This token will not be shown again. Store it securely and share it with the member in person.
            </Notice>
          </div>
          <DialogFooter>
            <Button onClick={handleTokenClose} aria-label="Close">Close</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  )
}

// ── Page ──────────────────────────────────────────────────────────────────────

const MemberDetailPage = () => {
  const { id } = useParams<{ id: string }>()
  const navigate = useNavigate()

  const [member, setMember] = useState<MemberResponse | null>(null)
  const [currentUser, setCurrentUser] = useState<AccountClaims | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)

  const [editing, setEditing] = useState(false)
  const [form, setForm] = useState<MemberFormState | null>(null)
  const [editError, setEditError] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)

  // Memoised so the card's load effect keys off the Member, not the render:
  // the adapter is a fresh object every call.
  const memberId = member?.id
  const federationStore = useMemo(
    () => (memberId === undefined ? null : memberFederationMemberships(memberId)),
    [memberId],
  )

  const [eraseDialogOpen, setEraseDialogOpen] = useState(false)
  const [eraseConfirmText, setEraseConfirmText] = useState("")
  const [erasing, setErasing] = useState(false)
  const [eraseError, setEraseError] = useState<string | null>(null)

  useEffect(() => {
    if (!id) return
    Promise.all([getMember(id), getMe()])
      .then(([m, u]) => {
        setMember(m)
        setCurrentUser(u)
      })
      .catch((err: unknown) => {
        setLoadError(errorMessage(err, "Failed to load member"))
      })
  }, [id])

  const isAdmin = currentUser?.role === "admin"
  const isErased = member !== null && member.anonymised_at !== null

  const startEdit = () => {
    if (member === null) return
    setForm(memberToForm(member))
    setEditError(null)
    setEditing(true)
  }

  const cancelEdit = () => {
    setEditing(false)
    setForm(null)
    setEditError(null)
  }

  const handleFormChange = <K extends keyof MemberFormState>(key: K, value: MemberFormState[K]) => {
    setForm((prev) => (prev !== null ? { ...prev, [key]: value } : prev))
  }

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!id || form === null) return
    setEditError(null)
    setSaving(true)
    try {
      const updated = await updateMember(id, memberFormToRequest(form))
      setMember(updated)
      setEditing(false)
      setForm(null)
    } catch (err) {
      setEditError(errorMessage(err, "Failed to save changes"))
    } finally {
      setSaving(false)
    }
  }

  const openEraseDialog = () => {
    setEraseConfirmText("")
    setEraseError(null)
    setEraseDialogOpen(true)
  }

  const closeEraseDialog = () => {
    setEraseDialogOpen(false)
    setEraseConfirmText("")
    setEraseError(null)
  }

  const handleErase = async () => {
    if (!id) return
    setErasing(true)
    setEraseError(null)
    try {
      const updated = await eraseMember(id)
      setMember(updated)
      closeEraseDialog()
    } catch (err) {
      setEraseError(errorMessage(err, "Failed to erase member"))
    } finally {
      setErasing(false)
    }
  }

  // Loading state
  if (member === null && loadError === null) {
    return (
      <div className="px-4 py-6 space-y-4">
        <Skeleton className="h-6 w-24" />
        <Skeleton className="h-8 w-48" />
        <Skeleton className="h-48 w-full rounded-xl" />
        <Skeleton className="h-32 w-full rounded-xl" />
      </div>
    )
  }

  // Error state
  if (loadError !== null) {
    return (
      <div className="px-4 py-6">
        <Button
          variant="ghost"
          size="sm"
          onClick={() => navigate("/members")}
          aria-label="Back to members list"
          className="mb-4"
        >
          <ArrowLeftIcon aria-hidden="true" />
          Back
        </Button>
        <ErrorText>{loadError}</ErrorText>
      </div>
    )
  }

  if (member === null) return null

  return (
    <div className="px-4 py-6 space-y-6">
      {/* Back nav */}
      <Button
        variant="ghost"
        size="sm"
        onClick={() => navigate("/members")}
        aria-label="Back to members list"
      >
        <ArrowLeftIcon aria-hidden="true" />
        Back
      </Button>

      {/* Name + status header */}
      <PageHeader
        title={formatMemberName(member)}
        description={member.email}
        action={
          isAdmin && !editing ? (
            <div className="flex gap-2">
              {member.membership_status === "archived" && !isErased && (
                <Button
                  variant="destructive"
                  size="sm"
                  onClick={openEraseDialog}
                  aria-label={`Delete ${formatMemberName(member)} permanently`}
                >
                  <Trash2Icon aria-hidden="true" />
                  Delete permanently
                </Button>
              )}
              {!isErased && (
                <Button
                  variant="outline"
                  size="sm"
                  onClick={startEdit}
                  aria-label={`Edit ${formatMemberName(member)}`}
                >
                  <PencilIcon aria-hidden="true" />
                  Edit
                </Button>
              )}
            </div>
          ) : null
        }
      />
      <div className="flex flex-wrap gap-2 -mt-4">
        <StatusBadge status={member.membership_status} />
        <RoleBadges member={member} />
      </div>

      {isErased && (
        <p className="text-xs text-muted-foreground" role="note">
          This member's personal data has been erased.
        </p>
      )}

      {/* Edit form */}
      {editing && form !== null && !isErased && (
        <Card>
          <CardHeader>
            <CardTitle>Edit member</CardTitle>
          </CardHeader>
          <CardContent>
            <EditForm
              form={form}
              saving={saving}
              error={editError}
              onSubmit={handleSave}
              onChange={handleFormChange}
              onCancel={cancelEdit}
            />
          </CardContent>
        </Card>
      )}

      {/* Read-only details */}
      {!editing && (
        <>
          <Card>
            <CardHeader>
              <CardTitle>Membership details</CardTitle>
            </CardHeader>
            <CardContent className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <Field label="First name" value={member.first_name} />
              <Field label="Surname" value={member.surname} />
              <Field label="Display name" value={member.display_name} />
              <Field label="Date of birth" value={member.dob !== null ? formatMemberDate(member.dob) : null} />
              <Field label="Join date" value={formatMemberDate(member.join_date)} />
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>Emergency contact</CardTitle>
            </CardHeader>
            <CardContent className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <Field label="Name" value={member.emergency_contact_name} />
              <Field label="Phone" value={member.emergency_contact_phone} />
            </CardContent>
          </Card>

          {/* Only Admins reach this page (App.tsx). */}
          <GradeCard memberId={member.id} mode="manage" />

          {federationStore !== null && (
            <FederationMembershipsCard store={federationStore} />
          )}

          <AttendanceHistoryCard memberId={member.id} collapsible />

          {isAdmin && (
            <RecoveryTokenCard memberId={member.id} memberName={formatMemberName(member)} />
          )}
        </>
      )}

      {/* Erase confirmation dialog */}
      <Dialog open={eraseDialogOpen} onOpenChange={(o) => { if (!o) closeEraseDialog() }}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Delete {formatMemberName(member)} permanently?</DialogTitle>
            <DialogDescription>
              This permanently erases this member's personal data (name, email, date of
              birth, emergency contact). This cannot be undone. Type{" "}
              <strong>{formatMemberName(member)}</strong> to confirm.
            </DialogDescription>
          </DialogHeader>
          <div className="space-y-2 py-1">
            <Label htmlFor="erase_confirm_input">Type the member's name to confirm</Label>
            <Input
              id="erase_confirm_input"
              value={eraseConfirmText}
              onChange={(e) => setEraseConfirmText(e.target.value)}
              placeholder={formatMemberName(member)}
              autoComplete="off"
            />
            <ErrorText>{eraseError}</ErrorText>
          </div>
          <DialogFooter>
            <Button
              variant="outline"
              onClick={closeEraseDialog}
              disabled={erasing}
            >
              Cancel
            </Button>
            <Button
              variant="destructive"
              onClick={() => void handleErase()}
              disabled={erasing || eraseConfirmText !== formatMemberName(member)}
              aria-label="Confirm delete member permanently"
            >
              {erasing ? "Deleting…" : "Delete permanently"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  )
}

export default MemberDetailPage
