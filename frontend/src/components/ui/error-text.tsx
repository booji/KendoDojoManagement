import type { ComponentProps } from "react"

import { cn } from "@/lib/utils"

type ErrorTextProps = ComponentProps<"p"> & {
  /** `sm` for inline use, such as in a table row or under a row of controls. */
  size?: "default" | "sm"
}

/**
 * An error shown on the page. It owns `role="alert"` because hand-written
 * copies lost it, so screen readers missed the error (#675). With no message
 * it renders nothing, so pass a nullable error straight in.
 */
const ErrorText = ({ size = "default", className, children, ...props }: ErrorTextProps) => {
  if (children === null || children === undefined || children === "") return null
  return (
    <p
      role="alert"
      className={cn(
        "text-destructive",
        size === "sm" ? "text-xs" : "text-sm",
        className,
      )}
      {...props}
    >
      {children}
    </p>
  )
}

export { ErrorText }
