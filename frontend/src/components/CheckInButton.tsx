import { useState } from "react"
import { checkIn } from "@/api/attendance"
import { errorMessage } from "@/api/client"
import { Button } from "@/components/ui/button"
import { ErrorText } from "@/components/ui/error-text"
import { cn } from "@/lib/utils"

type CheckInState =
  | { kind: "idle" }
  | { kind: "loading" }
  | { kind: "success" }
  | { kind: "error"; message: string }

type CheckInButtonProps = {
  sessionId: string
  /** Fits a table row. The default is full width and thumb-friendly (48px). */
  compact?: boolean
}

/** Checks the signed-in Member in to a Session and shows how it went. */
const CheckInButton = ({ sessionId, compact = false }: CheckInButtonProps) => {
  const [state, setState] = useState<CheckInState>({ kind: "idle" })

  const handleCheckIn = async () => {
    setState({ kind: "loading" })
    try {
      await checkIn(sessionId)
      setState({ kind: "success" })
    } catch (err) {
      setState({ kind: "error", message: errorMessage(err, "Failed to check in") })
    }
  }

  if (state.kind === "success") {
    return (
      <div
        className={cn(
          // Foreground text: `success` on its own tint is about 4:1 in the light
          // theme, below WCAG AA. Same pattern as `Notice`.
          "rounded-md border border-success/50 bg-success/10 text-sm font-medium text-foreground",
          compact
            ? "w-fit px-2.5 py-0.5"
            : "flex items-center justify-center w-full min-h-[48px]",
        )}
        role="status"
        aria-live="polite"
      >
        Checked in!
      </div>
    )
  }

  return (
    <div className={compact ? "space-y-1" : "space-y-2"}>
      <Button
        size={compact ? "sm" : "lg"}
        className={compact ? undefined : "w-full min-h-[48px]"}
        onClick={() => void handleCheckIn()}
        disabled={state.kind === "loading"}
        aria-label="Check in to this session"
      >
        {state.kind === "loading" ? "Checking in…" : "Check In"}
      </Button>
      {state.kind === "error" && (
        <ErrorText size="sm">{state.message}</ErrorText>
      )}
    </div>
  )
}

export default CheckInButton
