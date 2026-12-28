import { useEffect, useState } from "react"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import { Button } from "@/components/ui/button"
import { ErrorText } from "@/components/ui/error-text"
import { Skeleton } from "@/components/ui/skeleton"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import {
  type PendingGradeEntry,
  listPendingGrades,
  approveGrade,
  rejectGrade,
} from "@/api/grades"
import { errorMessage } from "@/api/client"
import { formatMemberDate } from "@/lib/date"
import { cn } from "@/lib/utils"
import { Section } from "@/components/ui/section"

// Admin Settings leaves this table about 220px at `md`, too little for its
// columns. Until there is room, the Member cell carries the proposal, so an
// Admin still sees what they approve (#704). Free text wraps anywhere: one long
// word would otherwise push Reject and Approve out of view.
const FROM_LG = "hidden lg:table-cell"
const FREE_TEXT = "min-w-24 whitespace-normal wrap-anywhere"

const formatDate = (value: string | null): string => {
  if (!value) return "Not provided"
  try {
    return formatMemberDate(value)
  } catch {
    return "Not provided"
  }
}

const TableSkeleton = () => (
  <div className="space-y-2" aria-busy="true" aria-label="Loading pending submissions">
    {Array.from({ length: 3 }).map((_, i) => (
      <Skeleton key={i} className="h-10 w-full" />
    ))}
  </div>
)

const GradesPage = () => {
  const [entries, setEntries] = useState<PendingGradeEntry[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [actionErrors, setActionErrors] = useState<Record<string, string>>({})
  const [busy, setBusy] = useState<Record<string, boolean>>({})

  useEffect(() => {
    listPendingGrades()
      .then((data) => {
        setEntries(data)
        setError(null)
      })
      .catch((err: unknown) => {
        setError(errorMessage(err, "Failed to load pending submissions"))
      })
      .finally(() => setLoading(false))
  }, [])

  const removeEntry = (id: string) =>
    setEntries((prev) => prev.filter((e) => e.id !== id))

  const clearActionError = (id: string) =>
    setActionErrors((prev) => {
      const next = { ...prev }
      delete next[id]
      return next
    })

  const handleApprove = (entry: PendingGradeEntry) => {
    setBusy((prev) => ({ ...prev, [entry.id]: true }))
    clearActionError(entry.id)
    approveGrade(entry.member_id, entry.id)
      .then(() => removeEntry(entry.id))
      .catch((err: unknown) => {
        const msg = errorMessage(err, "Failed to approve")
        setActionErrors((prev) => ({ ...prev, [entry.id]: msg }))
      })
      .finally(() => setBusy((prev) => ({ ...prev, [entry.id]: false })))
  }

  const handleReject = (entry: PendingGradeEntry) => {
    setBusy((prev) => ({ ...prev, [entry.id]: true }))
    clearActionError(entry.id)
    rejectGrade(entry.member_id, entry.id)
      .then(() => removeEntry(entry.id))
      .catch((err: unknown) => {
        const msg = errorMessage(err, "Failed to reject")
        setActionErrors((prev) => ({ ...prev, [entry.id]: msg }))
      })
      .finally(() => setBusy((prev) => ({ ...prev, [entry.id]: false })))
  }

  return (
    <Section heading="Grade management">

      <Card>
        <CardHeader>
          <CardTitle className="text-base">Pending submissions</CardTitle>
        </CardHeader>
        <CardContent>
          {loading && <TableSkeleton />}

          {!loading && error !== null && (
            <ErrorText>{error}</ErrorText>
          )}

          {!loading && error === null && entries.length === 0 && (
            <p className="text-sm text-muted-foreground">No pending submissions</p>
          )}

          {!loading && error === null && entries.length > 0 && (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Member</TableHead>
                  <TableHead className={FROM_LG}>Proposed grade</TableHead>
                  <TableHead className={FROM_LG}>Proposed date</TableHead>
                  <TableHead className="text-right">Actions</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {entries.map((entry) => (
                  <TableRow key={entry.id}>
                    <TableCell className={FREE_TEXT}>
                      <span className="font-medium">{entry.member_name}</span>
                      <div className="mt-1 lg:hidden">
                        <p>{entry.display_name}</p>
                        <p className="text-muted-foreground">
                          {formatDate(entry.promoted_at)}
                        </p>
                      </div>
                    </TableCell>
                    <TableCell className={cn(FROM_LG, FREE_TEXT)}>
                      {entry.display_name}
                    </TableCell>
                    <TableCell className={FROM_LG}>{formatDate(entry.promoted_at)}</TableCell>
                    {/* Wraps, so an error does not widen the column. */}
                    <TableCell className="whitespace-normal">
                      <div className="flex flex-col items-end gap-1">
                        <div className="flex flex-wrap items-center justify-end gap-2 xl:flex-nowrap">
                          <Button
                            variant="destructive"
                            size="sm"
                            disabled={busy[entry.id] === true}
                            onClick={() => handleReject(entry)}
                            aria-label={`Reject grade submission for ${entry.member_name}`}
                          >
                            Reject
                          </Button>
                          <Button
                            size="sm"
                            disabled={busy[entry.id] === true}
                            onClick={() => handleApprove(entry)}
                            aria-label={`Approve grade submission for ${entry.member_name}`}
                          >
                            Approve
                          </Button>
                        </div>
                        <ErrorText size="sm">{actionErrors[entry.id]}</ErrorText>
                      </div>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </CardContent>
      </Card>
    </Section>
  )
}

export default GradesPage
