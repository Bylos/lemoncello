# Contributing to Lemoncello

Issues and pull requests are welcome: bug reports, feature requests, documentation
fixes, new importers/formats, UI improvements — see the
[issue tracker](https://github.com/Bylos/lemoncello/issues) and open a
[pull request](https://github.com/Bylos/lemoncello/pulls). The
[roadmap](docs/dev/roadmap.md) describes current development priorities if you
want a bigger task to take on.

To work on the code:

1. Set up the development environment — **[docs/dev/setup.md](docs/dev/setup.md)**
   (system packages, uv, pnpm, local PostgreSQL/Redis, test database). The quick start
   above runs the API (`:8000`, Swagger at `/docs`), the worker and the UI (`:5173`).
2. Create a branch, make your change, and add a `CHANGELOG.md` entry under
   `[Unreleased]` describing it (user-facing changes; follow the existing style).
3. Run the quality gate — all must pass:

   ```bash
   uv run ruff check && uv run ruff format --check && uv run pytest
   cd frontend && pnpm build
   ```

4. Commit with a short conventional-style message (`feat:`, `fix:`, `docs:`, ... —
   see `git log`) and open the PR. CI runs on every push and must be green; keep PRs
   focused and describe the change and how you tested it.

Releases are cut by the maintainer from `master` (tag `vX.Y.Z` → CI → wheel + sdist +
Docker image + GitHub Release, see [docs/dev/release.md](docs/dev/release.md)).

By contributing, you agree that your contributions are licensed under
[GPL-3.0-or-later](LICENSE), like the rest of the project.
