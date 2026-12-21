# Documentation

The [README](../README.md) in the repository root is the overview.

**How it is built and how to use it**

- [architecture.md](architecture.md): every part of the system and why it is built that
  way: the containers, the code layers, the database, logins, the way from an upload to
  a searchable document, images and videos, answering a question, the agent, the model
  layer, cost controls, rate limits, and the limitations.
- [api.md](api.md): every route with its request, its answer and its errors, the rate
  limits, and the events of the answer stream.
- [runbook.md](runbook.md): the work on the server: update, accounts, keys and secrets,
  backup and restore, stopping the spending, reading the logs, and what to do when
  something is wrong.

**Single topics**

- [data-lifecycle.md](data-lifecycle.md): what must be cleaned up when users or documents
  are deleted. Read it before Phases 3, 6 and 9.
- [google-sign-in.md](google-sign-in.md): how to switch on "Continue with Google", how a
  login works, the account rules, and how to check it by hand.
- [deployment.md](deployment.md): the production stack (`docker-compose.prod.yml`): how
  to start it, secrets, what protects each container, trusted proxies and HSTS, backup
  and restore, what CI checks, and the list of open points of the server.
- [demo-server.md](demo-server.md): the server at Azure with HTTPS in front: the facts,
  the steps to build it again, what it costs, and what was checked on it.
