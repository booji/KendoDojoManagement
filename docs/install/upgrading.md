# Upgrading

An upgrade is three steps: back up, pull the image you pin, restart onto it.
Nothing in it touches a deployment file. Once installed, the compose file,
the units, the timers, the scripts, the env files and the Traefik config are
yours, edits included, and no upgrade step overwrites one (#604).

A release that changes one of those files says so in its release notes,
under **Operator action**. Read the notes before you upgrade, and apply each
action first, as [Operator actions](#operator-actions) describes.

## Quick self-host (Compose)

If your install is from before 0.2, do [the one-time
step](#the-first-upgrade-from-before-02) first: its `setup.sh upgrade` does
not check signatures.

```bash
./setup.sh upgrade
```

An upgrade runs `alembic upgrade head` against your live database, so this
takes a backup first: `deploy/bin/kendo-backup.sh` writes the database dump and
the uploads tarball to `~/backups` and says where. Then it pulls the image
`KENDO_IMAGE` in `.env` names and recreates the stack on it. It changes none of
your files.

Before any of that, it [checks the image's signature](#checking-an-image-came-from-this-repository)
and stops if this repository's release workflow did not sign it.

After it, `podman-compose logs migrate` names the schema revision the database
started at and the one it is at now, with each revision applied in between
(#606).

If the upgrade or the migration fails, it prints the exact
`kendo-restore.sh` command for the backup it just took. It also prints the
digest of the image that was running, to pin back to. Restoring the data alone
is only half a rollback, because the new image would migrate it straight back
up. Run every printed step: the last one re-runs `migrate`, which the app
needs after a restore (#481).

If your backups are encrypted, have the backup key to hand before you start:
a rollback restores the backup just taken, and `kendo-restore.sh` asks for the
key. `setup.sh upgrade` reminds you. See [Backups](backups.md#the-backup-key).

Some migrations check your data before changing the schema, and stop if they
find rows only you can decide about — for example an account that belongs to no
member, or a member whose email differs from the account that signs in as them
(#432). They stop before changing anything, name the rows, and say what to fix.
Fix those rows, then run `./setup.sh upgrade` again.

A plain `podman-compose pull && podman-compose up -d` is not enough on Podman:
podman-compose recreates a container only when the compose file changes, so a
new image under the same `:0.2` tag never starts.

## Hardened deployment (Quadlet)

If your install is from before 0.2, do [the one-time
step](#the-first-upgrade-from-before-02) first: its `setup.sh` has no `pull`.

`./setup.sh upgrade` is the Compose path only. On a Quadlet host, run these
steps as `kendo`:

```bash
# Back up first: kendo-migrate runs `alembic upgrade head` against your live
# database. This is the backup to restore if the upgrade fails — see
# Backups § Restore.
systemctl --user start kendo-backup.service

# Check the signature of every image the three Release units pin, then pull
# them. Restarting a unit never fetches a newer image under the same tag, so
# without this nothing changes. If it fails, stop here.
~/src/setup.sh pull --quadlet

# Restart onto it: kendo-migrate migrates, then the app starts.
systemctl --user restart kendo-migrate kendo-app

# Make sure Traefik is running. It needs kendo-app (Requires=), so systemd
# stops it whenever the app stops or fails to start, and restarting the app
# does not start it again. When Traefik is already running, this does nothing.
systemctl --user start kendo-traefik
```

Without that last line, a restart that failed once (say `kendo-migrate`
stopped on an error you then fixed) leaves the app running but the site
unreachable: the browser reports it cannot connect (#628).

Then, from your admin account, read what `kendo-migrate` did: the revision the
schema started at, each one applied, and the one it is at now (#606). On a
failure it says why. `kendo` cannot read the journal itself
([Deployment § Logs](../deployment.md#9-logs)):

```bash
sudo journalctl _UID=$(id -u kendo) _SYSTEMD_USER_UNIT=kendo-migrate.service --since "1 hour ago" --no-pager
```

If it failed, restore the backup taken above — [Backups § Restore](backups.md#restore).

Traefik and PostgreSQL run images their own units pin. A release that moves
one of those pins says so as an Operator action. Once you have edited the
unit, pull the new image and add `kendo-traefik` or `kendo-db` to the restart.

## The first upgrade from before 0.2

A `setup.sh` from before 0.2 has no `pull` or `bundle`, and its `upgrade`
does not check signatures. Take the new one first, once. It holds no setting
of yours. Use the digest from the **Image** heading of the release's notes, so
that you run exactly the image the release published:

```bash
mkdir -p ~/kendo-release
podman run --rm ghcr.io/booji/kendodojomanagement@sha256:<digest> init | tar -x -C ~/kendo-release

# Then one of these:
cp ~/kendo-release/setup.sh ./setup.sh                       # Compose, in the install directory
install -m 755 ~/kendo-release/setup.sh ~/src/setup.sh       # Quadlet, as kendo
```

This also leaves the release's files in `~/kendo-release` for its [Operator
actions](#operator-actions). Then go on with the routine upgrade.

## Operator actions

Each release's notes list every change to a deployment file under **Operator
action**, with a Compose heading and a Quadlet heading as each applies. Each
says what to change, and what happens if you do not. A new setting that has a
safe default needs no action. Apply them before the routine upgrade above, so
that its restart picks them up.

To see the release's version of a file, extract the release's bundle into a
directory of its own. Never extract it over your install: the bundle's files
would replace yours. This checks the signature of the image you are upgrading
to, then puts its files in `~/kendo-release`. On Compose:

```bash
./setup.sh bundle
```

On Quadlet:

```bash
~/src/setup.sh bundle --quadlet
```

A `setup.sh` from before 0.2 has no `bundle`: see [the first upgrade from
before 0.2](#the-first-upgrade-from-before-02).

Compare the file the action names with your copy, and carry the change into
yours, keeping your own edits — the firewalld ports of [Deployment §
1.2](../deployment.md#12-allow-rootless-binding-of-ports-80443) in
`kendo-traefik.container`, say:

| Bundle file | Your copy on Compose | Your copy on Quadlet | Then |
|---|---|---|---|
| `deploy/quadlet/*` | — | `~/.config/containers/systemd/` | `systemctl --user daemon-reload`, then restart the unit |
| `deploy/systemd/*` | — | `~/.config/systemd/user/` | `systemctl --user daemon-reload`; `enable --now` a new timer |
| `deploy/bin/*` | `deploy/bin/` | `~/.local/bin/` (`install -m 755`) | nothing: the next backup runs it |
| `docker-compose.yml` | `docker-compose.yml` | — | the routine upgrade recreates the stack |
| `setup.sh` | `setup.sh` | `~/src/setup.sh` | nothing: take it whole, it holds no setting of yours |
| `.env.example` | `.env` | — | the routine upgrade |
| `deploy/env/kendo-app.env.example` | `kendo-app.env` | `~/kendo/kendo-app.env` | the routine upgrade |
| `deploy/traefik/selfhost/` | `deploy/traefik/selfhost/` | — | Traefik reloads `dynamic/` by itself; restart the proxy for `traefik.yml` |
| `deploy/traefik/` | — | `~/kendo/traefik/` | Traefik reloads `dynamic/` by itself; restart `kendo-traefik` for `traefik.yml` |

A changed unit needs the `daemon-reload` before its restart: Quadlet generates
the service from the file only then. An env file needs only the restart.

### A new setting in the env file

When a release adds a setting without a safe default, its Operator action
names it. The app does not see a key that is absent from your env file: the
unit and the compose file pass that one file and nothing else. To find every
key the release's example has that yours lacks, compare **keys**, not lines.
Values legitimately differ per host, so a plain `diff` is all noise. On
Quadlet:

```bash
diff <(grep -oE '^[A-Z0-9_]+=' ~/kendo/kendo-app.env | tr -d = | sort) \
     <(grep -oE '^[A-Z0-9_]+=' ~/kendo-release/deploy/env/kendo-app.env.example | tr -d = | sort)
```

On Compose, compare `kendo-app.env` in the install directory instead. Empty
output means nothing new. A `>` line is a setting you lack: copy it across
with its comment. Then, once the routine upgrade has restarted the app, check
that the app received it. A restart proves the unit started, not that the
value arrived:

```bash
podman exec kendo-app printenv APP_ENV JWT_EXPIRE_MINUTES   # Quadlet
podman-compose exec app printenv APP_ENV JWT_EXPIRE_MINUTES # Compose
# APP_ENV=production
# JWT_EXPIRE_MINUTES=480
```

## When the host moves to Podman 6

An OS update can bring Podman 6 and crun 1.31 together. Either can keep the
stack from starting. Your data is not affected. Do not run `podman system
reset`, which deletes it.

**`permission denied` on `/var/lib/containers/storage` or
`/run/containers/storage`.** Podman 6 applies the storage paths in
`storage.conf` to every user, and on some hosts they are root's. Point Podman
back at your own storage, as the user that owns the containers:

```bash
mkdir -p ~/.config/containers/storage.conf.d
printf '[storage]\ngraphroot = "%s/.local/share/containers/storage"\nrunroot = "/run/user/%s/containers"\n' \
  "$HOME" "$(id -u)" > ~/.config/containers/storage.conf.d/10-rootless.conf
```

From 0.2, `./setup.sh check` (with `--quadlet` on Quadlet) recognises this
and prints the same command. After running it, make sure `podman volume ls` lists your existing volumes **before**
you start anything: starting without them creates new, empty ones.

**`open …/merged/run/secrets/…: No such file or directory`.** crun 1.31 cannot
mount a secret into a read-only container that has no writable `/run/secrets`.
From 0.2 the compose file and the units have one. On an older copy, add it.
On Compose, in `docker-compose.yml`, add `- /run/secrets` under `tmpfs:` in
`x-hardening`. On Quadlet, as `kendo`:

```bash
cd ~/.config/containers/systemd
for u in kendo-app kendo-migrate kendo-ip-retention kendo-traefik; do
  mkdir -p $u.container.d
  printf '[Container]\nTmpfs=/run/secrets\n' > $u.container.d/20-secrets-tmpfs.conf
done
systemctl --user daemon-reload
systemctl --user reset-failed
```

Then start the stack: `podman-compose up -d --force-recreate` on Compose, or
`systemctl --user start kendo-app kendo-traefik` on Quadlet.

## Pinning a Version, and rolling back

The units pin the Release line's moving tag, `:0.2`, so the routine upgrade
takes each patch release. To run an exact Version instead, such as a release
candidate or the one you ran before, edit the pin. Then run the routine
upgrade, which pulls what the pin names.

On Quadlet, the pin is `Image=` in `kendo-app.container`,
`kendo-migrate.container` and `kendo-ip-retention.container`. Keep the three
the same:

```bash
TAG=0.2.0-rc1   # the tag to run
cd ~/.config/containers/systemd
sed -i "s|^Image=.*|Image=ghcr.io/booji/kendodojomanagement:$TAG|" \
  kendo-app.container kendo-migrate.container kendo-ip-retention.container
systemctl --user daemon-reload
```

On Compose, the pin is `KENDO_IMAGE` in `.env`: the image name, a colon and
the tag.

Rolling back is the same edit, back to the tag you ran before. A migration
has to be undone too, so restore the backup the upgrade took, after the edit:
[Backups § Restore](backups.md#restore) ends by restarting `kendo-migrate`, on
the image the pin now names. A failed `./setup.sh upgrade` prints these steps
for you, with the digest of the image that was running.

## Checking an image came from this repository

Each release image is signed by the release workflow with
[cosign](https://docs.sigstore.dev/cosign/) keyless signing (#457). An upgrade
checks that signature before it pulls, and then pulls exactly the image it
checked (#518): `./setup.sh upgrade` on Compose, `~/src/setup.sh pull
--quadlet` on Quadlet. cosign runs in a container, so there is nothing to
install, but the host must be able to reach `ghcr.io` and Sigstore.

If the check fails, nothing has been changed. After a network error, try again
later. "No matching signatures" or "no signatures found" means this repository
did not sign the image: do not run it, unless you are going back to a release
from before images were signed. To go on without the check, for that or for a
Sigstore outage you cannot wait out, put `KENDO_SKIP_SIGNATURE_CHECK=1` in
front of the same command:

```bash
KENDO_SKIP_SIGNATURE_CHECK=1 ./setup.sh upgrade
```

An image of your own, under any other name, is not checked, and the command
says so.

A first install, and a `podman pull` you run by hand, are not checked: Podman
cannot check these signatures itself yet (#663). To check an image yourself,
with cosign installed:

```bash
cosign verify ghcr.io/booji/kendodojomanagement:0.2 \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com \
  --certificate-identity-regexp '^https://github\.com/booji/KendoDojoManagement/\.github/workflows/release\.yml@refs/tags/v'
```

It fails unless the image's digest was signed by that workflow on a release
tag. The signature is recorded in Sigstore's public transparency log, which
names this repository, the workflow and the release tag.

## Upgrading to a new Release line

Within a Release line (`:0.2`) every upgrade is the routine one above, plus
any Operator actions its notes list. The exception is a security fix that
cannot avoid breaking: its release notes say so under a Security heading, and
the upgrade stops until you have acted. Moving to the next (`:0.3`) is a
**Breaking change**: it needs a step only you can take, or carries a migration
that returning to the previous image cannot undo. Each one gets its own
section here, headed "Upgrading to 0.Y", with the operator action its release
notes list. Read it before you change the pin.

### Upgrading to 0.2

From 0.1. An install that stays on `:0.1` gets no more fixes, security fixes
included. Do the steps in this order: the first four while 0.1 is still running.

**1. Take the new `setup.sh`**, once: [the first upgrade from before
0.2](#the-first-upgrade-from-before-02). It checks each image's signature before
an upgrade, so the host must be able to reach `ghcr.io` and Sigstore.

**2. Check the settings in `kendo-app.env`.** The app now refuses to start on a
value it used to misread (#689). If you never changed these lines from the
example file, there is nothing to do. On Compose, in the install directory:

```bash
grep -nE '^(COOKIE_SECURE|TRUST_PROXY_XFF|ALLOW_TEST_AUTH|JWT_EXPIRE_MINUTES|SESSION_MAX_MINUTES|WEBAUTHN_CHALLENGE_TTL_SECONDS)=' kendo-app.env
```

On Quadlet, as `kendo`, the same with `~/kendo/kendo-app.env`. Correct any line
that breaks these rules:

- `COOKIE_SECURE` and `TRUST_PROXY_XFF` are `true`/`false`, `yes`/`no`,
  `on`/`off` or `1`/`0`, in any case. Before, everything except `true` silently
  meant false, so `TRUST_PROXY_XFF=1` now turns the setting **on**. That is right
  behind Traefik. If the app can be reached without the proxy, set it to `false`.
- `COOKIE_SECURE` must be true when `APP_ENV=production`. Set it to `true` or
  remove the line.
- `ALLOW_TEST_AUTH` should not be in this file. Remove it if it is.
- `JWT_EXPIRE_MINUTES`, `SESSION_MAX_MINUTES` and
  `WEBAUTHN_CHALLENGE_TTL_SECONDS` are whole numbers above 0.
- Write each value bare: no quotes, and no comment after it on the same line. A
  blank value means the default.

If you do not, the site stays down after the upgrade until you correct the line
and restart. The log names the setting, and no data is affected.

**3. Give the containers a writable `/run/secrets`**, or they stop starting once
an OS update brings crun 1.31 (#664). On Compose, in `docker-compose.yml`, add one
line under `tmpfs:` in `x-hardening`:

```yaml
  tmpfs:
    - /tmp
    - /run/secrets
```

On Quadlet, add `Tmpfs=/run/secrets` below `Tmpfs=/tmp` in
`kendo-app.container`, `kendo-migrate.container`, `kendo-ip-retention.container`
and `kendo-traefik.container`. A host that already has it in a drop-in needs no
change.

**4. See which old Invites will be deleted**, if you want to keep a record. Erasing
a Member used to leave behind the Invite they joined with, and their name and
email in it (#711). The upgrade permanently deletes every redeemed Invite that
matches no current Member. That includes old Invites of Members whose email has
changed since they joined. Those Members and their Accounts are not affected. On
Quadlet, as `kendo`:

```bash
podman exec kendo-db psql -U kendo -d kendo -c "
  SELECT email, first_name, surname, redeemed_at FROM invites
  WHERE redeemed_at IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM members WHERE members.email = lower(invites.email))"
```

On Compose, the same with `podman-compose exec db` in place of `podman exec
kendo-db`. Unredeemed Invites are kept, and can still name someone erased before
this release: look through the Invites list in Admin Settings afterwards.

**5. Change the pin, and upgrade.** On Compose, in the install directory:

```bash
sed -i 's|^KENDO_IMAGE=.*|KENDO_IMAGE=ghcr.io/booji/kendodojomanagement:0.2|' .env
./setup.sh upgrade
```

On Quadlet, as `kendo`, edit the pin in the three units, then run the [routine
upgrade](#hardened-deployment-quadlet):

```bash
cd ~/.config/containers/systemd
sed -i 's|^Image=.*|Image=ghcr.io/booji/kendodojomanagement:0.2|' \
  kendo-app.container kendo-migrate.container kendo-ip-retention.container
systemctl --user daemon-reload
```

**Going back to 0.1** needs the backup this upgrade took as well as the old pin:
[Pinning a Version, and rolling back](#pinning-a-version-and-rolling-back). Only
that backup still has the deleted Invites.

**Restore backups as a pair from now on.** A replaced logo or login background is
deleted, so an older database alone can name an image that is gone: give
`kendo-restore.sh` the uploads tarball with the same timestamp.

## From a release candidate: splitting `.env` once

Quick self-host only, and only for a host set up with `v0.1.0-rc1` or
`v0.1.0-rc2`. Those kept every app setting in `.env`. From `v0.1.0-rc3` the
app reads its settings from `kendo-app.env` next to `docker-compose.yml`
instead, written from `deploy/env/kendo-app.env.example`, the file the
hardened deployment uses too (#603). `.env` keeps only the image pin, the db
settings and the secrets. `./setup.sh upgrade` stops, before it backs up or
changes anything, while `kendo-app.env` is missing.

`.env` pins the rc it was set up with, so first point `KENDO_IMAGE` at the
release ([Pinning a Version](#pinning-a-version-and-rolling-back)). Extract
that release's bundle, as [Operator actions](#operator-actions) describes.
Then, in the directory that holds `.env`, take its `setup.sh`, compose file
and env example, and create `kendo-app.env` once:

```bash
cp ~/kendo-release/setup.sh setup.sh
cp ~/kendo-release/docker-compose.yml docker-compose.yml
mkdir -p deploy/env
cp ~/kendo-release/deploy/env/kendo-app.env.example deploy/env/
cp deploy/env/kendo-app.env.example kendo-app.env
```

The rc's own `setup.sh upgrade` would refresh the bundle itself and recreate
the stack without `kendo-app.env`; the new one does neither.

If you had edited `docker-compose.yml` (a BYO certificate's mount, say), make
the same edit again in the new one.

Then copy your own values from `.env` into `kendo-app.env`, key for key:
`WEBAUTHN_RP_ID`, `WEBAUTHN_ORIGIN`, `CORS_ORIGINS` and `TZ` always, and any
other app setting you changed from its default (`JWT_EXPIRE_MINUTES`,
`SESSION_MAX_MINUTES`, the `*_MIN_DURATION_MS` floors and so on). A wrong
`WEBAUTHN_*` value here makes every passkey ceremony fail, so check those
three against your domain. Leave the secrets in `.env`: `DATABASE_URL`,
`MIGRATION_DATABASE_URL`, `JWT_SECRET`, `SETUP_TOKEN` and `POSTGRES_*` never
go in `kendo-app.env`, because the app reads that file whole and must never
see the superuser login (ADR-0007).

The app settings left in `.env` are ignored from now on. Delete them, so that
nobody tunes a value there that never reaches the app. Keep `KENDO_IMAGE`,
`TZ` (the db's), `POSTGRES_*`, `MIGRATION_DATABASE_URL`, `DATABASE_URL`,
`JWT_SECRET` and `SETUP_TOKEN`. Then upgrade as usual:

```bash
./setup.sh upgrade
./setup.sh check
```

## From `v0.1.0-rc1` on Quadlet: installing the backup units once

A Quadlet host set up with `v0.1.0-rc1` has no backup units: `setup.sh
--quadlet` installs them from `v0.1.0-rc2` (#576). Without them the routine
upgrade's first step fails. Install them once, as `kendo`, from the release's
bundle extracted as [Operator actions](#operator-actions) describes:

```bash
cd ~/kendo-release
install -m 755 deploy/bin/kendo-backup.sh deploy/bin/kendo-restore.sh ~/.local/bin/
cp deploy/systemd/kendo-backup.service deploy/systemd/kendo-backup.timer ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now kendo-backup.timer
```
