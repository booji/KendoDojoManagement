import { lazy, Suspense, useState } from "react"
import { fetchAttendanceReport, downloadAttendanceCsv } from "@/api/reports"
import type { AttendanceReport } from "@/api/reports"
import { isApiError } from "@/api/auth"
import { formatSessionDate } from "@/lib/date"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Skeleton } from "@/components/ui/skeleton"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { DownloadIcon } from "lucide-react"
import { PageHeader } from "@/components/ui/page-header"
import { EmptyState } from "@/components/ui/empty-state"

// Recharts is big and only Admins open this tab: keep it out of the main bundle.
const ChartsTab = lazy(() => import("@/components/reports/ChartsTab"))

// ── Attendance tab ─────────────────────────────────────────────────────────────

const toYMD = (ms: number) => new Date(ms).toISOString().slice(0, 10)

const AttendanceSection = () => {
  const [dateFrom, setDateFrom] = useState(() =>
    toYMD(Date.now() - 30 * 24 * 60 * 60 * 1000)
  )
  const [dateTo, setDateTo] = useState(() => toYMD(Date.now()))
  const [report, setReport] = useState<AttendanceReport | null>(null)
  const [loading, setLoading] = useState(false)
  const [downloading, setDownloading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const handleGenerate = async () => {
    setError(null)
    setLoading(true)
    try {
      const data = await fetchAttendanceReport(dateFrom, dateTo)
      setReport(data)
    } catch (err) {
      setError(isApiError(err) ? err.message : "Failed to generate report")
    } finally {
      setLoading(false)
    }
  }

  const handleDownload = async () => {
    setDownloading(true)
    try {
      await downloadAttendanceCsv(dateFrom, dateTo)
    } catch (err) {
      setError(isApiError(err) ? err.message : "Failed to download CSV")
    } finally {
      setDownloading(false)
    }
  }

  return (
    <div className="space-y-6">
      {/* Date range controls */}
      <div className="flex flex-col sm:flex-row gap-3 sm:items-end">
        <div className="space-y-1 flex-1">
          <Label htmlFor="date-from">From</Label>
          <Input
            id="date-from"
            type="date"
            value={dateFrom}
            onChange={(e) => setDateFrom(e.target.value)}
            aria-label="Start date"
          />
        </div>
        <div className="space-y-1 flex-1">
          <Label htmlFor="date-to">To</Label>
          <Input
            id="date-to"
            type="date"
            value={dateTo}
            onChange={(e) => setDateTo(e.target.value)}
            aria-label="End date"
          />
        </div>
        <Button
          size="lg"
          onClick={() => void handleGenerate()}
          disabled={loading}
          aria-label="Generate attendance report"
          className="w-full sm:w-auto"
        >
          {loading ? "Generating…" : "Generate"}
        </Button>
        <Button
          size="lg"
          variant="outline"
          onClick={() => void handleDownload()}
          disabled={report === null || downloading}
          aria-label="Download attendance CSV"
          className="w-full sm:w-auto"
        >
          <DownloadIcon aria-hidden="true" className="size-4" />
          <span>{downloading ? "Downloading…" : "Download CSV"}</span>
        </Button>
      </div>

      {error !== null && (
        <p className="text-sm text-destructive" role="alert">
          {error}
        </p>
      )}

      {loading && (
        <div className="space-y-3">
          {Array.from({ length: 4 }).map((_, i) => (
            <Skeleton key={i} className="h-10 w-full rounded-lg" />
          ))}
        </div>
      )}

      {!loading && report !== null && (
        <div className="space-y-8">
          {/* Sessions table */}
          <div>
            <h2 className="text-base font-semibold mb-3">
              Sessions ({report.sessions.length})
            </h2>
            {report.sessions.length === 0 ? (
              <EmptyState message="No sessions in this date range." />
            ) : (
              <Table aria-label="Sessions summary">
                <TableHeader>
                  <TableRow>
                    <TableHead>Date</TableHead>
                    <TableHead className="text-right">Headcount</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {report.sessions.map((s) => (
                    <TableRow key={s.session_id}>
                      <TableCell>{formatSessionDate(s.date)}</TableCell>
                      <TableCell className="text-right tabular-nums">{s.headcount}</TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            )}
          </div>

          {/* Member attendance rates table */}
          <div>
            <h2 className="text-base font-semibold mb-3">
              Member attendance rates
            </h2>
            {report.member_rates.length === 0 ? (
              <EmptyState message="No member data." />
            ) : (
              <Table aria-label="Member attendance rates">
                <TableHeader>
                  <TableRow>
                    <TableHead>Member</TableHead>
                    <TableHead className="text-right hidden sm:table-cell">Sessions Attended</TableHead>
                    <TableHead className="text-right">Rate</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {report.member_rates.map((m) => (
                    <TableRow key={m.member_id}>
                      <TableCell className="font-medium whitespace-normal">{m.display_name}</TableCell>
                      <TableCell className="text-right tabular-nums hidden sm:table-cell">{m.sessions_attended}</TableCell>
                      <TableCell className="text-right tabular-nums">{(m.attendance_rate * 100).toFixed(0)}%</TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            )}
          </div>
        </div>
      )}
    </div>
  )
}

// ── Main page ──────────────────────────────────────────────────────────────────

const ReportsPage = () => (
  <div className="px-4 py-6">
    <div className="mb-6">
      <PageHeader title="Reports" />
    </div>

    <Tabs defaultValue="charts">
      <TabsList className="mb-6">
        <TabsTrigger value="charts">Charts</TabsTrigger>
        <TabsTrigger value="attendance">Attendance</TabsTrigger>
      </TabsList>

      <TabsContent value="attendance">
        <AttendanceSection />
      </TabsContent>

      <TabsContent value="charts">
        <Suspense fallback={<Skeleton className="h-64 w-full rounded-lg" />}>
          <ChartsTab />
        </Suspense>
      </TabsContent>
    </Tabs>
  </div>
)

export default ReportsPage
