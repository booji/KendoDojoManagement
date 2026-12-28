import { Link } from "react-router-dom"
import { AuthCard } from "@/components/AuthCard"

// Members join by invite only (#472): there is no anonymous registration.
const RegisterPage = () => (
  <AuthCard
    title="Joining the dojo"
    description="Accounts are by invitation"
  >
    <p className="text-sm">
      To create an account, ask your dojo for an invite. It comes as a link
      that sets up your passkey.
    </p>
    <p className="text-center text-sm text-muted-foreground">
      Already have an account?{" "}
      <Link to="/login" className="text-primary underline-offset-4 hover:underline">
        Sign in
      </Link>
    </p>
  </AuthCard>
)

export default RegisterPage
