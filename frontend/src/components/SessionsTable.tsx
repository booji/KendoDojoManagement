import { useState } from "react"
import { Link, useNavigate } from "react-router-dom"
import SessionTypeDot from "@/components/SessionTypeDot"
import type { SessionInstance, SessionType } from "@/api/sessions"
import CheckInButton from "@/components/CheckInButton"
import { Checkbox } from "@/components/ui/checkbox"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { formatSessionDate } from "@/lib/date"
import { distinctSessionTypes } from "@/lib/sessionTypes"

export type SessionsTableProps = {
  sessions: SessionInstance[]
  typeMap: Map<string, SessionType>
  isAdmin: boolean
}

const formatDate = (dateStr: string): string => formatSessionDate(dateStr)

const isUpcoming = (s: SessionInstance): boolean =>
  new Date(`${s.date}T${s.start_time}`) >= new Date()

const CheckInCell = ({ session }: { session: SessionInstance }) => {
  if (session.cancelled || !isUpcoming(session)) return null

  // Stopped here rather than on the button: while disabled it takes no pointer
  // events, so a second click would reach the row and open the Session.
  return (
    <div className="w-fit max-w-48" onClick={(e) => e.stopPropagation()}>
      <CheckInButton sessionId={session.id} compact />
    </div>
  )
}

const SessionsTable = ({ sessions, typeMap, isAdmin }: SessionsTableProps) => {
  const [showPast, setShowPast] = useState(false)
  const navigate = useNavigate()

  const filtered = showPast ? sessions : sessions.filter(isUpcoming)

  return (
    <div data-testid="sessions-table">
      <div className="flex items-center justify-end mb-3">
        <label className="flex items-center gap-2 text-sm cursor-pointer select-none">
          <Checkbox
            checked={showPast}
            onCheckedChange={setShowPast}
            aria-label="Show past sessions"
          />
          Show past sessions
        </label>
      </div>

      <Table aria-label="Sessions">
        <TableHeader>
          <TableRow>
            <TableHead>Date</TableHead>
            <TableHead>Title</TableHead>
            <TableHead>Type</TableHead>
            <TableHead>Time</TableHead>
            <TableHead>Duration</TableHead>
            <TableHead>Location</TableHead>
            {isAdmin && (
              <TableHead>Attendees</TableHead>
            )}
            <TableHead>Status</TableHead>
            <TableHead>Actions</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {filtered.map((session) => (
            <TableRow
              key={session.id}
              className={`relative cursor-pointer${session.cancelled ? " opacity-60" : ""}`}
              onClick={() => navigate(`/sessions/${session.id}`)}
            >
              <TableCell>
                <Link
                  to={`/sessions/${session.id}`}
                  className="block after:absolute after:inset-0 after:content-['']"
                  aria-label={`${formatDate(session.date)} ${session.title}`}
                >
                  {formatDate(session.date)}
                </Link>
              </TableCell>
              <TableCell className="min-w-40 whitespace-normal">{session.title}</TableCell>
              <TableCell>
                <div className="flex flex-wrap items-center gap-x-2">
                  {distinctSessionTypes(session.segments, typeMap).map((t) => (
                    <span key={t.id} className="inline-flex items-center gap-1 text-xs">
                      <SessionTypeDot colour={t.colour} />
                      {t.name}
                    </span>
                  ))}
                </div>
              </TableCell>
              <TableCell>{session.start_time}</TableCell>
              <TableCell>{session.duration_minutes} min</TableCell>
              <TableCell className="whitespace-normal">{session.location ?? "—"}</TableCell>
              {isAdmin && (
                <TableCell>{session.attendance_count}</TableCell>
              )}
              <TableCell>
                {session.cancelled && <span>Cancelled</span>}
              </TableCell>
              {/* Wraps, so a check-in error does not widen the column. */}
              <TableCell className="whitespace-normal">
                <div className="relative z-10">
                  <CheckInCell session={session} />
                </div>
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  )
}

export default SessionsTable
