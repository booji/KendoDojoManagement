import { useRef, useState, type ReactNode } from "react"

import { errorMessage } from "@/api/client"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"

type ConfirmDialogProps = {
  open: boolean
  /** Called on Cancel, Esc and ✕, and after `onConfirm` resolves. */
  onClose: () => void
  title: string
  description: ReactNode
  actionLabel: string
  /** Replaces `actionLabel` while the action runs, e.g. "Deleting…". */
  busyLabel: string
  /** Shown when `onConfirm` rejects with no message of its own. */
  errorFallback: string
  destructive?: boolean
  /** Runs the action. Reject to keep the dialog open and show the error. */
  onConfirm: () => Promise<void>
}

/**
 * Asks before an action the user just chose: `Cancel` | `<action>`.
 *
 * Cancel takes the focus, so Enter on open never confirms (#492). While the
 * action runs nothing can be clicked and the dialog cannot be dismissed, so it
 * runs once and its result is always seen.
 */
const ConfirmDialog = ({
  open,
  onClose,
  title,
  description,
  actionLabel,
  busyLabel,
  errorFallback,
  destructive = false,
  onConfirm,
}: ConfirmDialogProps) => {
  const cancelRef = useRef<HTMLButtonElement>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const close = () => {
    if (busy) return
    setError(null)
    onClose()
  }

  const handleConfirm = async () => {
    setBusy(true)
    setError(null)
    try {
      await onConfirm()
      onClose()
    } catch (err) {
      setError(errorMessage(err, errorFallback))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Dialog open={open} onOpenChange={(o) => { if (!o) close() }}>
      <DialogContent initialFocus={cancelRef} showCloseButton={!busy}>
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription>{description}</DialogDescription>
        </DialogHeader>
        {error !== null && (
          <p className="text-sm text-destructive" role="alert">{error}</p>
        )}
        <DialogFooter>
          <Button ref={cancelRef} variant="outline" onClick={close} disabled={busy}>
            Cancel
          </Button>
          <Button
            variant={destructive ? "destructive" : "default"}
            onClick={() => void handleConfirm()}
            disabled={busy}
          >
            {busy ? busyLabel : actionLabel}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

export default ConfirmDialog
