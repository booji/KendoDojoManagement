import type { ComponentProps } from "react"

import { cn } from "@/lib/utils"

/**
 * A boxed warning. The text is `foreground`, not `warning`: the light theme's
 * amber on its own tint is about 2:1, far below WCAG AA (#676). Dimmer text
 * such as `muted-foreground` also falls short on the tint.
 */
const Notice = ({ className, ...props }: ComponentProps<"div">) => (
  <div
    data-slot="notice"
    className={cn(
      "rounded-lg border border-warning/50 bg-warning/10 px-4 py-3 text-sm text-foreground",
      className,
    )}
    {...props}
  />
)

export { Notice }
