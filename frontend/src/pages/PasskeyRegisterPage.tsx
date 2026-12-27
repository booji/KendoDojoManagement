import { useState, useEffect } from "react"
import { useNavigate } from "react-router-dom"
import { AuthCard } from "@/components/AuthCard"
import { Button } from "@/components/ui/button"
import { Notice } from "@/components/ui/notice"
import { SuccessText } from "@/components/ui/success-text"
import { performPasskeyAdd } from "@/api/auth"
import { errorMessage } from "@/api/client"
import { isRecoverySession, clearRecoveryToken, getRecoveryToken } from "@/lib/recoverySession"

// Decode the JWT email claim to show whose Account the passkey is for
const emailFromToken = (token: string | null): string | null => {
  if (!token) return null
  try {
    const payload = JSON.parse(atob(token.split(".")[1])) as Record<string, unknown>
    return typeof payload.email === "string" ? payload.email : null
  } catch {
    return null
  }
}

type PageState =
  | { status: "idle" }
  | { status: "registering" }
  | { status: "success" }
  | { status: "error"; message: string }

const PasskeyRegisterPage = () => {
  const navigate = useNavigate()
  const [recoveryActive] = useState(() => isRecoverySession())
  const [email] = useState(() => emailFromToken(getRecoveryToken()))
  const [pageState, setPageState] = useState<PageState>({ status: "idle" })

  // If no recovery session and we somehow land here, bounce to login
  useEffect(() => {
    if (!recoveryActive) {
      navigate("/login", { replace: true })
    }
  }, [recoveryActive, navigate])

  const handleRegister = async () => {
    const token = getRecoveryToken()
    if (!token || !isRecoverySession()) {
      setPageState({ status: "error", message: "Your recovery session has expired." })
      return
    }

    setPageState({ status: "registering" })

    try {
      await performPasskeyAdd(token)
      clearRecoveryToken()
      setPageState({ status: "success" })
    } catch (err) {
      setPageState({
        status: "error",
        message: errorMessage(err, "Passkey registration failed"),
      })
    }
  }

  const handleContinue = () => {
    navigate("/")
  }

  if (!recoveryActive) {
    return null
  }

  return (
    <AuthCard
      title="Register your passkey"
      description={
        <>
          Create a passkey for <strong>{email}</strong> to restore secure access to your
          account.
        </>
      }
      above={
        /* Recovery session banner — always shown on this page */
        <Notice data-testid="recovery-session-banner" role="alert">
          You&apos;re using a recovery session &mdash; please register your passkey to restore full
          access.
        </Notice>
      }
    >
      {pageState.status === "success" ? (
        <>
          <SuccessText>Passkey registered successfully.</SuccessText>

          {/* Stale passkey recommendation — shown after successful registration via recovery */}
          <div
            data-testid="stale-passkey-recommendation"
            className="rounded-lg border border-border bg-muted px-4 py-3 text-sm text-muted-foreground"
            role="note"
          >
            You may have stale passkeys from before. Consider reviewing your passkeys and
            removing any you no longer need.
          </div>

          <Button size="lg" className="w-full" onClick={handleContinue}>
            Go to dashboard
          </Button>
        </>
      ) : (
        <>
          {pageState.status === "error" && (
            <p className="text-sm text-destructive" role="alert">
              {pageState.message}
            </p>
          )}
          <Button
            size="lg"
            className="w-full"
            disabled={pageState.status === "registering"}
            onClick={() => void handleRegister()}
          >
            {pageState.status === "registering"
              ? "Registering…"
              : "Register passkey"}
          </Button>
        </>
      )}
    </AuthCard>
  )
}

export default PasskeyRegisterPage
