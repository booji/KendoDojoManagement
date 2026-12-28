import { useCallback, useEffect, useRef, useState } from "react"
import { format, parseISO } from "date-fns"
import { ChevronDownIcon, ChevronUpIcon, PencilIcon } from "lucide-react"

import {
  ASSIGNABLE_GRADES,
  approveGrade,
  getCurrentGrade,
  getGradeHistory,
  proposeGrade,
  rejectGrade,
  setMemberGrade,
} from "@/api/grades"
import type { GradeHistoryEntry, SetGradeRequest } from "@/api/grades"
import { errorMessage } from "@/api/client"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { ErrorText } from "@/components/ui/error-text"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import { Skeleton } from "@/components/ui/skeleton"
import { formatMemberDate } from "@/lib/date"

type GradeCardProps = {
  memberId: string
  /**
   * What the viewer may do. "manage": an Admin sets a Grade, and approves or
   * rejects a pending one. "submit": a Member submits their own for an Admin to
   * confirm. "view": neither; the API refuses a submission from an Admin.
   */
  mode: "manage" | "submit" | "view"
}

type GradeWrite = "saved" | "submitted" | "approved"

// The write worked and only the reading back did not, so each message says so:
// one that reads as a failed write invites a retry, which records the grade
// twice (#703).
const REFRESH_FAILED: Record<GradeWrite, { history: string; current: string; both: string }> = {
  saved: {
    history:
      "The grade was saved, but the grade history could not be refreshed. Reload the page to see it.",
    current:
      "The grade was saved, but the current grade could not be refreshed. Reload the page to see it.",
    both: "The grade was saved, but the current grade and the grade history could not be refreshed. Reload the page to see them.",
  },
  submitted: {
    history:
      "The grade was submitted, but the grade history could not be refreshed. Reload the page to see it.",
    current:
      "The grade was submitted, but the current grade could not be refreshed. Reload the page to see it.",
    both: "The grade was submitted, but the current grade and the grade history could not be refreshed. Reload the page to see them.",
  },
  approved: {
    history:
      "The grade was approved, but the grade history could not be refreshed. Reload the page to see it.",
    current:
      "The grade was approved, but the current grade could not be refreshed. Reload the page to see it.",
    both: "The grade was approved, but the current grade and the grade history could not be refreshed. Reload the page to see them.",
  },
}

/** The one form a viewer gets: an Admin records a Grade, a Member submits one. */
const FORMS = {
  manage: {
    write: setMemberGrade,
    open: "Edit grade",
    openLabel: "Edit member grade",
    icon: PencilIcon,
    done: "saved",
    title: "Set grade",
    description: "Assign a confirmed grade to this member.",
    selectLabel: "Select grade",
    submit: "Save",
    submitLabel: "Save grade",
    submitting: "Saving…",
    failed: "Failed to set grade",
  },
  submit: {
    write: proposeGrade,
    open: "Submit my grade",
    openLabel: "Submit my grade",
    icon: null,
    done: "submitted",
    title: "Submit my grade",
    description: "Propose your own grade for admin confirmation.",
    selectLabel: "Select grade to propose",
    submit: "Submit",
    submitLabel: "Submit grade proposal",
    submitting: "Submitting…",
    failed: "Failed to propose grade",
  },
} as const

/** A Member's current Grade and Grade History, with what the viewer may do. */
const GradeCard = ({ memberId, mode }: GradeCardProps) => {
  const [history, setHistory] = useState<GradeHistoryEntry[] | null>(null)
  const [currentGrade, setCurrentGrade] = useState<string | null>(null)
  const [gradesError, setGradesError] = useState<string | null>(null)
  const [historyOpen, setHistoryOpen] = useState(false)

  // One grade write at a time: true until its refresh has landed too.
  const [busy, setBusy] = useState(false)

  const form = mode === "view" ? null : FORMS[mode]
  const [formOpen, setFormOpen] = useState(false)
  const [grade, setGrade] = useState<string>("")
  const [awardedAt, setAwardedAt] = useState<string>("")
  const [formError, setFormError] = useState<string | null>(null)

  // Keyed by entry id, so each error shows beside the entry it is about.
  const [actionErrors, setActionErrors] = useState<Record<string, string | null>>({})

  const setActionError = (entryId: string, message: string | null) =>
    setActionErrors((prev) => ({ ...prev, [entryId]: message }))

  const latestLoad = useRef(0)

  // Never throws: once `after` has been written, nothing that fails here may be
  // taken for a failed write (#703).
  const loadGrades = useCallback(
    (after?: GradeWrite): Promise<void> => {
      const load = ++latestLoad.current
      return Promise.allSettled([getGradeHistory(memberId), getCurrentGrade(memberId)]).then(
        ([entries, current]) => {
          // The page's first load can land after the refresh that follows a write.
          if (load !== latestLoad.current) return

          if (entries.status === "fulfilled") setHistory(entries.value)
          if (current.status === "fulfilled") {
            // The server owns the current-Grade rule (#565): no current Grade is Mukyū.
            setCurrentGrade(current.value?.display_name ?? "Mukyū")
          }

          if (entries.status === "fulfilled" && current.status === "fulfilled") {
            setGradesError(null)
          } else if (after !== undefined) {
            const messages = REFRESH_FAILED[after]
            if (current.status === "fulfilled") setGradesError(messages.history)
            else if (entries.status === "fulfilled") setGradesError(messages.current)
            else setGradesError(messages.both)
          } else if (entries.status === "rejected") {
            setGradesError(errorMessage(entries.reason, "Failed to load grade history"))
          } else if (current.status === "rejected") {
            setGradesError(errorMessage(current.reason, "Failed to load current grade"))
          }
        },
      )
    },
    [memberId],
  )

  useEffect(() => {
    void loadGrades()
  }, [loadGrades])

  const openForm = () => {
    setGrade("")
    setAwardedAt("")
    setFormError(null)
    setFormOpen(true)
  }

  // Not while a write runs: closed then, a refusal would never be seen (#707).
  const closeForm = () => {
    if (!busy) setFormOpen(false)
  }

  const handleSubmit = async () => {
    if (form === null || !grade) return
    setBusy(true)
    setFormError(null)
    try {
      const body: SetGradeRequest = { grade }
      // Midnight in the viewer's zone, which the history shows dates in. As UTC
      // midnight, the day before would show anywhere west of it.
      if (awardedAt) body.awarded_at = parseISO(awardedAt).toISOString()
      await form.write(memberId, body)
      setFormOpen(false)
      // Where "awaiting confirmation" tells a Member that it arrived.
      if (mode === "submit") setHistoryOpen(true)
      await loadGrades(form.done)
    } catch (err) {
      setFormError(errorMessage(err, form.failed))
    } finally {
      setBusy(false)
    }
  }

  const handleApprove = async (entryId: string) => {
    setBusy(true)
    setActionError(entryId, null)
    try {
      const updated = await approveGrade(memberId, entryId)
      setHistory((prev) =>
        prev === null ? null : prev.map((e) => (e.id === updated.id ? updated : e))
      )
      await loadGrades("approved")
    } catch (err) {
      setActionError(entryId, errorMessage(err, "Failed to approve grade"))
    } finally {
      setBusy(false)
    }
  }

  const handleReject = async (entryId: string) => {
    setBusy(true)
    setActionError(entryId, null)
    try {
      await rejectGrade(memberId, entryId)
      setHistory((prev) =>
        prev === null ? null : prev.filter((e) => e.id !== entryId)
      )
    } catch (err) {
      setActionError(entryId, errorMessage(err, "Failed to reject grade"))
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <Card data-tour="grade">
        <CardHeader className="flex flex-row items-center justify-between">
          <CardTitle>Grade</CardTitle>
          {form !== null && (
            <Button
              variant="outline"
              size="sm"
              onClick={openForm}
              disabled={busy}
              aria-label={form.openLabel}
            >
              {form.icon !== null && <form.icon className="h-4 w-4 mr-1" aria-hidden="true" />}
              {form.open}
            </Button>
          )}
        </CardHeader>
        <CardContent className="space-y-3">
          {history === null && currentGrade === null && gradesError === null ? (
            <Skeleton className="h-5 w-32" />
          ) : (
            <>
              {currentGrade !== null && (
                <p className="text-sm font-medium">{currentGrade}</p>
              )}
              <ErrorText>{gradesError}</ErrorText>

              {history !== null && history.length > 0 && (
                <div>
                  <button
                    type="button"
                    className="flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground transition-colors"
                    onClick={() => setHistoryOpen((o) => !o)}
                    aria-expanded={historyOpen}
                    aria-controls="grade-history-list"
                  >
                    {historyOpen ? (
                      <ChevronUpIcon className="h-3 w-3" aria-hidden="true" />
                    ) : (
                      <ChevronDownIcon className="h-3 w-3" aria-hidden="true" />
                    )}
                    {historyOpen ? "Hide" : "Show"} grade history ({history.length})
                  </button>

                  {historyOpen && (
                    <ol
                      id="grade-history-list"
                      className="mt-2 space-y-1 border-l-2 border-border pl-3"
                    >
                      {history.map((entry) => (
                        <li key={entry.id} className="text-sm flex items-center gap-2 flex-wrap">
                          <span className="font-medium">{entry.display_name}</span>
                          {entry.status === "pending" && (
                            <Badge variant="warning">awaiting confirmation</Badge>
                          )}
                          <span className="text-muted-foreground text-xs">
                            {formatMemberDate(entry.promoted_at)}
                          </span>
                          {mode === "manage" && entry.status === "pending" && (
                            <span className="flex gap-1 ml-auto">
                              <Button
                                variant="outline"
                                size="xs"
                                className="text-destructive"
                                onClick={() => void handleReject(entry.id)}
                                disabled={busy}
                                aria-label={`Reject ${entry.display_name}`}
                              >
                                Reject
                              </Button>
                              <Button
                                variant="outline"
                                size="xs"
                                className="text-success"
                                onClick={() => void handleApprove(entry.id)}
                                disabled={busy}
                                aria-label={`Approve ${entry.display_name}`}
                              >
                                Approve
                              </Button>
                            </span>
                          )}
                          <ErrorText size="sm" className="w-full text-right">
                            {actionErrors[entry.id]}
                          </ErrorText>
                        </li>
                      ))}
                    </ol>
                  )}
                </div>
              )}
            </>
          )}
        </CardContent>
      </Card>

      {form !== null && (
        <Dialog open={formOpen} onOpenChange={(o) => { if (!o) closeForm() }}>
          <DialogContent showCloseButton={!busy}>
            <DialogHeader>
              <DialogTitle>{form.title}</DialogTitle>
              <DialogDescription>{form.description}</DialogDescription>
            </DialogHeader>
            <div className="space-y-4 py-1">
              <div className="space-y-1">
                <Label htmlFor="grade_select_trigger">Grade</Label>
                <Select value={grade} onValueChange={(v) => setGrade(v ?? "")}>
                  <SelectTrigger id="grade_select_trigger" className="w-full" aria-label={form.selectLabel}>
                    <SelectValue placeholder="Select a grade…" />
                  </SelectTrigger>
                  <SelectContent>
                    {ASSIGNABLE_GRADES.map((g) => (
                      <SelectItem key={g.value} value={g.value}>
                        {g.label}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>

              <div className="space-y-1">
                <Label htmlFor="awarded_at_input">Date awarded (optional)</Label>
                <Input
                  id="awarded_at_input"
                  type="date"
                  value={awardedAt}
                  max={format(new Date(), "yyyy-MM-dd")}
                  onChange={(e) => setAwardedAt(e.target.value)}
                  aria-describedby="awarded_at_help"
                />
                <p id="awarded_at_help" className="text-xs text-muted-foreground">
                  Leave blank for today.
                </p>
              </div>

              <ErrorText>{formError}</ErrorText>
            </div>
            <DialogFooter>
              <Button variant="outline" onClick={closeForm} disabled={busy}>
                Cancel
              </Button>
              <Button
                onClick={() => void handleSubmit()}
                disabled={busy || !grade}
                aria-label={form.submitLabel}
              >
                {busy ? form.submitting : form.submit}
              </Button>
            </DialogFooter>
          </DialogContent>
        </Dialog>
      )}
    </>
  )
}

export default GradeCard
