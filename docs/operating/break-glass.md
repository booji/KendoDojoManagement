# Break-glass recovery

Use this when the only admin is locked out and has no recovery codes.

```bash
podman exec kendo-app python -m app.cli create-recovery-token <email>
```

This prints a single-use plaintext token valid for **60 minutes**. Redeem it at:

- **API:** `POST /auth/recovery/redeem` — body `{"email": "<email>", "code": "<token>"}`
- **Login page:** enter the email and paste the token into the recovery code field

The command refuses a Member whose Membership Status is `archived` or
`suspended`, because they cannot sign in. Reinstate them first by setting
`membership_status` to `active`.

Security notes:
- Run this command on the server only — never over an untrusted network.
- The token is stored as a bcrypt hash; the plaintext is never persisted.
- Each use is recorded in the app's log as `admin_token_generated` with `"source":"cli"`
  ([Security events](../deployment.md#security-events)). The token and the email are not.
  Run any other way than `podman exec` beside the app, it shows that line on your
  terminal instead.
- Delete the token from your terminal history after use.
