import { useEffect, useState } from "react"
import { ChevronDownIcon, ChevronUpIcon } from "lucide-react"
import { getMemberAttendanceHistory } from "@/api/attendance"
import type { MemberAttendanceRecord } from "@/api/attendance"
import { errorMessage } from "@/api/client"
import { formatSessionDate } from "@/lib/date"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import { ErrorText } from "@/components/ui/error-text"
import { Skeleton } from "@/components/ui/skeleton"

type AttendanceHistoryCardProps = {
  memberId: string
  /**
   * Hide the list behind a Show/Hide toggle, starting collapsed. The Member
   * page needs it: the unpaged history would push the cards below it down.
   */
  collapsible?: boolean
}

const sessionCount = (n: number): string => `${n} ${n === 1 ? "session" : "sessions"}`

const AttendanceHistoryCard = ({ memberId, collapsible = false }: AttendanceHistoryCardProps) => {
  const [records, setRecords] = useState<MemberAttendanceRecord[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [open, setOpen] = useState(false)

  useEffect(() => {
    getMemberAttendanceHistory(memberId)
      .then(setRecords)
      .catch((err: unknown) => {
        setError(errorMessage(err, "Failed to load attendance history"))
      })
  }, [memberId])

  return (
    <Card>
      <CardHeader>
        <CardTitle>
          Attendance History
          {!collapsible && records !== null && records.length > 0 &&
            ` · ${sessionCount(records.length)}`}
        </CardTitle>
      </CardHeader>
      <CardContent>
        {error !== null ? (
          <ErrorText>{error}</ErrorText>
        ) : records === null ? (
          <div className="space-y-2">
            <Skeleton className="h-5 w-full" />
            <Skeleton className="h-5 w-3/4" />
          </div>
        ) : records.length === 0 ? (
          <p className="text-sm text-muted-foreground">No attendance records yet</p>
        ) : (
          <div>
            {collapsible && (
              <button
                type="button"
                className="flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground transition-colors"
                onClick={() => setOpen((o) => !o)}
                aria-expanded={open}
                aria-controls="attendance-history-list"
              >
                {open ? (
                  <ChevronUpIcon className="h-3 w-3" aria-hidden="true" />
                ) : (
                  <ChevronDownIcon className="h-3 w-3" aria-hidden="true" />
                )}
                {open ? "Hide" : "Show"} attendance ({sessionCount(records.length)})
              </button>
            )}

            {(open || !collapsible) && (
              <ol
                id="attendance-history-list"
                className="mt-2 space-y-1 border-l-2 border-border pl-3"
              >
                {records.map((record) => (
                  <li key={record.id} className="text-sm">
                    <span>{record.session_title}</span>
                    <span className="text-muted-foreground ml-2 text-xs">
                      {formatSessionDate(record.session_date)}
                    </span>
                  </li>
                ))}
              </ol>
            )}
          </div>
        )}
      </CardContent>
    </Card>
  )
}

export default AttendanceHistoryCard
