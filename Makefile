# Auto-detect container runtime: prefer podman-compose, fall back to docker compose
ifeq ($(shell command -v podman-compose 2>/dev/null),)
  COMPOSE  := docker compose
  RUNTIME  := docker
else
  COMPOSE  := podman-compose
  RUNTIME  := podman
endif

# --env-file makes .env.dev available for variable substitution in the compose
# file itself (POSTGRES_PORT), not just inside the containers (#275).
COMPOSE_DEV  := $(COMPOSE) -f docker-compose.dev.yml --env-file .env.dev
COMPOSE_TEST := $(COMPOSE) -f docker-compose.test.yml
COMPOSE_PROD := $(COMPOSE) -f docker-compose.yml

# A bare `make` used to run the first target, which was `dev` — an exploratory
# keystroke started a foreground image build. It now lists the targets (#373).
.DEFAULT_GOAL := help

.PHONY: dev test screenshots build down down-selfhost clean logs migrate certs certs-force help

## certs: Generate the dev TLS certificate if one is missing or untrusted
certs:
	@deploy/bin/dev-certs.sh

## certs-force: Reissue the dev TLS certificate even if one is already there
certs-force:
	@deploy/bin/dev-certs.sh --force

## dev: Start the dev stack with hot-reload
dev: certs
	$(COMPOSE_DEV) down --remove-orphans 2>/dev/null || true
	$(RUNTIME) rm -f kendodojomanagement_db_1 kendodojomanagement_backend_1 kendodojomanagement_frontend_1 2>/dev/null || true
	# --build below puts current frontend packages in the image, but Compose
	# mounts this volume over them and only fills it when it is empty. Kept, it
	# goes stale and Vite fails on any package added since. It holds only
	# installed packages; the database volume is left alone.
	$(RUNTIME) volume rm -f kendodojo-dev_frontend_node_modules
	# --build for the same reason as the test target below (#221, #332): without
	# it Compose reuses the cached backend-dev-deps image, so a newly pinned
	# runtime dependency is simply absent and the backend dies at import with
	# ModuleNotFoundError. Layer caching keeps this a no-op otherwise.
	$(COMPOSE_DEV) up --build

## test: Start the test watcher stack (rebuilds the image so pinned dev deps are present)
test:
	# --build rebuilds when the Dockerfile or backend/uv.lock change, so a
	# newly pinned dev dependency (e.g. freezegun) can't be missing from a stale
	# cached image and masquerade as a collection error (see #221). Docker layer
	# caching keeps this a no-op when nothing relevant changed.
	$(COMPOSE_TEST) up --build

## screenshots: Regenerate the session-calendar screenshots in docs/assets from made-up data
screenshots:
	$(COMPOSE_TEST) run --rm -v $(CURDIR)/docs/assets:/screenshots \
	  -e PYTEST_TARGET=tests/docs_screenshots.py test

## build: Build the production image (re-resolving base images)
build:
	# --pull re-resolves node:22-slim and python:3.13-slim against the registry.
	# Both tags float to the latest patch upstream, but a build reuses whatever
	# digest is already in local storage, so without this a machine keeps
	# building on the base it first pulled — silently, for as long as it lives.
	# Tagged localhost/kendodojo:latest rather than built through the compose
	# file: the prod services reference the published image now (ADR-0004), so a
	# contributor points KENDO_IMAGE at this build to run it.
	$(RUNTIME) build --pull -t localhost/kendodojo:latest .

## down: Stop the stacks this checkout starts (dev and test)
down:
	# Deliberately not the quick self-host. On a laptop that leg only prints
	# variable-substitution warnings for an absent .env; on a self-hosting
	# machine it takes the dojo offline. Same reasoning as `clean` declining to
	# remove the production volume: stopping the dojo is a deliberate act.
	$(COMPOSE_DEV) down --remove-orphans
	$(COMPOSE_TEST) down --remove-orphans

## down-selfhost: Stop the quick self-host stack - takes the dojo offline
down-selfhost:
	$(COMPOSE_PROD) down --remove-orphans

## clean: Remove this project's containers, dev/test volumes and images
clean:
	# Dev and test data is disposable — the stacks recreate it on next start.
	$(COMPOSE_DEV) down -v --remove-orphans 2>/dev/null || true
	$(COMPOSE_TEST) down -v --remove-orphans 2>/dev/null || true
	# No -v for prod: that volume holds a real dojo's database. Removing it is
	# a deliberate act, not branch cleanup — `podman volume rm kendodojo_pgdata`.
	$(COMPOSE_PROD) down --remove-orphans 2>/dev/null || true
	# `run --rm` containers survive an interrupted run (Ctrl-C, a timeout) and
	# keep their image and anonymous volumes alive with them. `down` does not
	# know about them; they are not services.
	@ids=$$($(RUNTIME) ps -aq --filter name=kendodojo); \
	  [ -n "$$ids" ] && $(RUNTIME) rm -f $$ids || echo "no stray containers"
	@ids=$$($(RUNTIME) images -q --filter reference='kendodojo*'); \
	  [ -n "$$ids" ] && $(RUNTIME) rmi -f $$ids || echo "no project images"
	# The test db declares no named volume, but postgres:16-alpine has a VOLUME
	# directive — so every start strands an unlabelled ~48MB anonymous volume
	# that `down -v` does not collect. Those have 64-hex names; every volume
	# worth keeping (kendodojo_pgdata above all) is named, so the pattern is
	# the safety rail. `volume prune` would take the production database.
	@ids=$$($(RUNTIME) volume ls -q --filter dangling=true | grep -E '^[0-9a-f]{64}$$'); \
	  [ -n "$$ids" ] && $(RUNTIME) volume rm $$ids || echo "no anonymous volumes"
	# Every --build that changes a layer orphans the previous one. Dangling
	# images belong to no project, so this is the one system-wide step.
	$(RUNTIME) image prune -f
	$(RUNTIME) system df

## logs: Tail logs from running dev services
logs:
	$(COMPOSE_DEV) logs -f

## migrate: Run alembic upgrade head on the dev database and re-provision the app user
migrate:
	# The migrate service, not `exec backend alembic`: the backend logs in as the
	# restricted app user, which cannot change the schema (ADR-0007).
	$(COMPOSE_DEV) run --rm migrate

## help: List all targets with descriptions
help:
	@grep -E '^## ' Makefile | sed 's/## //' | column -t -s ':'
