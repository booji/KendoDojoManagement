import { cn } from "@/lib/utils"

type SessionTypeDotProps = {
  colour: string | null
  /** "sm" fits the 10px text of a calendar chip. */
  size?: "default" | "sm"
  /** Names the type on hover, for a dot with no type name beside it. */
  title?: string
}

/** The dot marking a Session Type; a neutral one when the type has no colour. */
const SessionTypeDot = ({ colour, size = "default", title }: SessionTypeDotProps) => (
  <span
    data-testid="colour-dot"
    className={cn("inline-block shrink-0 rounded-full", size === "sm" ? "size-1.5" : "size-2")}
    style={{ backgroundColor: colour ?? "var(--muted-foreground)" }}
    title={title}
    aria-hidden={title === undefined ? "true" : undefined}
  />
)

export default SessionTypeDot
