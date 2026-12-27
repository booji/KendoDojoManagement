import type { ReactNode } from "react"

import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card"

interface AuthCardProps {
  title: ReactNode
  description: ReactNode
  /** Extra content above the card, such as the Dojo's logo or a notice. */
  above?: ReactNode
  children: ReactNode
}

/** The whole of a signed-out page: one card, centred on the screen. */
const AuthCard = ({ title, description, above, children }: AuthCardProps) => (
  <div className="flex min-h-screen items-center justify-center px-4 py-8">
    <div className="flex w-full max-w-sm flex-col gap-4">
      {above}
      <Card>
        <CardHeader>
          <CardTitle>{title}</CardTitle>
          <CardDescription>{description}</CardDescription>
        </CardHeader>
        <CardContent className="flex flex-col gap-4">{children}</CardContent>
      </Card>
    </div>
  </div>
)

export { AuthCard }
export type { AuthCardProps }
