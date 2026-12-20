# Documentation

Architecture, API and runbook guides are written in Phase 11.

- [data-lifecycle.md](data-lifecycle.md): what must be cleaned up when users or documents
  are deleted. Read it before Phases 3, 6 and 9.
- [google-sign-in.md](google-sign-in.md): how to switch on "Continue with Google", how a
  login works, the account rules, and how to check it by hand.
- [deployment.md](deployment.md): the production stack (`docker-compose.prod.yml`): how
  to start it, secrets, what protects each container, trusted proxies and HSTS, backup
  and restore, what does not carry over to Render, and the list of deployment blockers.
