import type { MembershipStatus } from "@/api/members"
import { Badge } from "@/components/ui/badge"
import { cn } from "@/lib/utils"

const STATUS_VARIANTS: Record<MembershipStatus, "success" | "secondary" | "destructive" | "outline"> = {
  active: "success",
  inactive: "secondary",
  suspended: "destructive",
  archived: "outline",
}

export const StatusBadge = ({ status }: { status: MembershipStatus }) => (
  <Badge
    variant={STATUS_VARIANTS[status]}
    aria-label={`Membership status: ${status}`}
  >
    {status.charAt(0).toUpperCase() + status.slice(1)}
  </Badge>
)

type RoleBadgesProps = {
  member: { is_coach: boolean; is_first_aider: boolean }
  className?: string
}

/** Renders nothing for a Member who is neither Coach nor First Aider. */
export const RoleBadges = ({ member, className }: RoleBadgesProps) => {
  if (!member.is_coach && !member.is_first_aider) return null
  return (
    <div className={cn("flex flex-wrap gap-1", className)}>
      {member.is_coach && <Badge variant="secondary">Coach</Badge>}
      {member.is_first_aider && <Badge variant="outline">First Aider</Badge>}
    </div>
  )
}
