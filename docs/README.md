# Documentation

The [README](../README.md) in the repository root is the overview. Architecture, API
and runbook guides are written in Phase 11.2.

- [data-lifecycle.md](data-lifecycle.md): what must be cleaned up when users or documents
  are deleted. Read it before Phases 3, 6 and 9.
- [google-sign-in.md](google-sign-in.md): how to switch on "Continue with Google", how a
  login works, the account rules, and how to check it by hand.
- [deployment.md](deployment.md): the production stack (`docker-compose.prod.yml`): how
  to start it, secrets, what protects each container, trusted proxies and HSTS, backup
  and restore, what CI checks, and the list of open points of the server.
- [demo-server.md](demo-server.md): the server at Azure with HTTPS in front: the facts,
  the steps to build it again, what it costs, and what was checked on it.
