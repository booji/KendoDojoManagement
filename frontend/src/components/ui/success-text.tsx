import type { ReactNode } from "react"

/**
 * Inline confirmation that something worked. Use it on the page, card or
 * dialog background only: on a muted or tinted one, `success` drops below
 * WCAG AA in the light theme (#676).
 */
const SuccessText = ({ children }: { children: ReactNode }) => (
  <span className="text-sm text-success" role="status">
    {children}
  </span>
)

export { SuccessText }
