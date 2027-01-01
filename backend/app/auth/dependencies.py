from typing import Annotated

from fastapi import Depends

from app.auth.account_recovery import AccountRecovery
from app.auth.account_repository import (
    AbstractAccountRepository,
    SqlAccountRepository,
)
from app.auth.attempt_repository import AbstractAttemptRepository, SqlAttemptRepository
from app.auth.auth_session_repository import (
    AbstractAuthSessionRepository,
    SqlAuthSessionRepository,
)
from app.auth.invite_repository import AbstractInviteRepository, SqlInviteRepository
from app.auth.passkey_ceremony import PasskeyCeremony
from app.auth.passkey_repository import AbstractPasskeyRepository, SqlPasskeyRepository
from app.auth.recovery_repository import (
    AbstractAdminTokenRepository,
    AbstractRecoveryRepository,
    SqlAdminTokenRepository,
    SqlRecoveryRepository,
)
from app.auth.webauthn_verifier import PyWebAuthnVerifier
from app.db.unit_of_work import AbstractUnitOfWork
from app.dependencies import get_uow


def get_passkey_repo(
    uow: Annotated[AbstractUnitOfWork, Depends(get_uow)],
) -> AbstractPasskeyRepository:
    return SqlPasskeyRepository(uow.session)


def get_recovery_repo(
    uow: Annotated[AbstractUnitOfWork, Depends(get_uow)],
) -> AbstractRecoveryRepository:
    return SqlRecoveryRepository(uow.session)


def get_attempt_repo(
    uow: Annotated[AbstractUnitOfWork, Depends(get_uow)],
) -> AbstractAttemptRepository:
    return SqlAttemptRepository(uow.session)


def get_admin_token_repo(
    uow: Annotated[AbstractUnitOfWork, Depends(get_uow)],
) -> AbstractAdminTokenRepository:
    return SqlAdminTokenRepository(uow.session)


def get_invite_repo(
    uow: Annotated[AbstractUnitOfWork, Depends(get_uow)],
) -> AbstractInviteRepository:
    return SqlInviteRepository(uow.session)


def get_auth_session_repo(
    uow: Annotated[AbstractUnitOfWork, Depends(get_uow)],
) -> AbstractAuthSessionRepository:
    return SqlAuthSessionRepository(uow.session)


def get_account_repo(
    uow: Annotated[AbstractUnitOfWork, Depends(get_uow)],
) -> AbstractAccountRepository:
    return SqlAccountRepository(uow.session)


def get_passkey_ceremony(
    accounts: Annotated[AbstractAccountRepository, Depends(get_account_repo)],
    passkeys: Annotated[AbstractPasskeyRepository, Depends(get_passkey_repo)],
) -> PasskeyCeremony:
    return PasskeyCeremony(accounts, passkeys, PyWebAuthnVerifier())


def get_account_recovery(
    accounts: Annotated[AbstractAccountRepository, Depends(get_account_repo)],
    codes: Annotated[AbstractRecoveryRepository, Depends(get_recovery_repo)],
    admin_tokens: Annotated[
        AbstractAdminTokenRepository, Depends(get_admin_token_repo)
    ],
    attempts: Annotated[AbstractAttemptRepository, Depends(get_attempt_repo)],
    auth_sessions: Annotated[
        AbstractAuthSessionRepository, Depends(get_auth_session_repo)
    ],
) -> AccountRecovery:
    return AccountRecovery(accounts, codes, admin_tokens, attempts, auth_sessions)
