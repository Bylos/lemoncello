# Release procedure (from M4 on)

How a SemVer tag becomes the artifacts of the active publication channels. Reference for
the channel strategy: [publication_channels.md](publication_channels.md); milestone plan:
[roadmap.md](roadmap.md) ("Releases & publication channels"); when a bump changes
dependencies or the reference distribution, follow
[upgrade-policy.md](upgrade-policy.md).

## Decided items (settled in M4)

- **Single version source**: `importlib.metadata.version("lemoncello")` (i.e.
  `[project].version` in `pyproject.toml`, exposed as `lemoncello.__version__`). The
  FastAPI app version, `GET /`, `GET /health` and the release workflow all read it —
  the version is never duplicated in code.
- **Wheel distribution**: GitHub Releases only (public PyPI optional later). The wheel
  and sdist are built with hatchling (`uv build`) and must install and run **outside
  the repository tree** (verified in CI on every tag).
- **Default local port**: 8000 (plain HTTP; TLS/reverse proxy are the user's own).
- **Python environment**: a dedicated venv (uv/pipx) for installs, never the system
  Python.
- **Support matrix**: Debian 12+ and Ubuntu 24.04 LTS+ (bare metal, VM or LXC).
- **`GET /health`**: `{"status": "ok"|"degraded", "version": …, "checks": {"database": …,
  "redis": …}}` — HTTP 200 when ok, 503 when degraded. Consumed by `install.sh`, the
  Proxmox script and the compose healthchecks (M6).

## Release model

- **SemVer**. The alpha (0.x) may break the configuration format; the
  `lemoncello.env` format is **frozen** before the channel 2 catalog submission and the
  channel 3 `latest` image.
- **One tag = all artifacts of the active channels**, published together: source
  release + wheel + sdist (from M4), then + Docker image (from M9). A release never
  updates one channel without the others.

## Procedure: cutting a release

1. Move the `## [Unreleased]` section of `CHANGELOG.md` to a new versioned section
   `## [x.y.z] - YYYY-MM-DD` (Keep a Changelog format) and open a fresh empty
   `[Unreleased]` section.
2. Bump `[project].version` in `pyproject.toml` to the release version (this is the only
   place the version is written).
3. Commit on `master` (`uv run ruff check`, `uv run ruff format --check`,
   `uv run pytest` and `cd frontend && pnpm build` must be green; CI runs on the push).
4. Tag and push the tag (requires explicit approval):
   ```bash
   git tag vX.Y.Z
   git push origin vX.Y.Z
   ```
5. The `release` workflow (`.github/workflows/release.yml`) runs on the tag:
   - fails if the tag does not match the package version (step 2 is mandatory);
   - builds the wheel + sdist with `uv build`;
   - smoke-tests the wheel in a throwaway venv outside the repository tree
     (import + `app.version`);
   - creates the GitHub **pre-release** `vX.Y.Z` (always `--prerelease`) and attaches
     `dist/*.whl` and `dist/*.tar.gz` (+ `frontend-dist.tgz`); the **release notes are
     the version's `CHANGELOG.md` section**, extracted automatically by the workflow
     (no manual copy). Re-pushing the tag updates the existing pre-release
     (idempotent `gh release edit --prerelease` + `upload --clobber`).
6. Check the run on
   <https://github.com/Bylos/lemoncello/actions/workflows/release.yml> and the
   pre-release on <https://github.com/Bylos/lemoncello/releases>.
7. **Validate, then publish**: smoke-test the pre-release (e.g. `install.sh --upgrade
   --version vX.Y.Z` on a test LXC, or the compose e2e against the tagged image),
   then publish it manually — GitHub UI (« Publish release », uncheck pre-release),
   or `gh api -X PATCH repos/Bylos/lemoncello/releases/<id> -f prerelease=false`.
   Until published, the pre-release is invisible to `releases/latest`: a plain
   `install.sh --upgrade` / `update` only follows published releases, while
   `--version vX.Y.Z` explicitly selects the pre-release.

## Installing a release

```bash
python3 -m venv /opt/lemoncello/venv   # dedicated venv, never the system Python
/opt/lemoncello/venv/bin/pip install lemoncello-X.Y.Z-py3-none-any.whl  # from the GitHub Release
```

Then configure `/etc/lemoncello.env`, apply migrations and start the services — the
full procedure per channel is documented in `docs/install-manual.md` (M6), the Proxmox
script (M9) and `docs/install-docker.md` (M9).
