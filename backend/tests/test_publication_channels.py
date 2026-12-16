"""Static tests for the M9 Docker Compose channel (Dockerfile / compose.yaml / scripts).

None of these need a Docker daemon: they check the image definition (wheel-based,
pinned MuseScore, subprocess containment), the compose topology and the shell scripts.
The real end-to-end run is `scripts/test-compose.sh`, executed by docker.yml in CI.
"""

import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
DOCKERFILE = REPO_ROOT / "Dockerfile"
COMPOSE = REPO_ROOT / "compose.yaml"
ENTRYPOINT = REPO_ROOT / "scripts" / "docker-entrypoint.sh"
TEST_COMPOSE = REPO_ROOT / "scripts" / "test-compose.sh"
NGINX_SITE = REPO_ROOT / "scripts" / "docker-nginx-site.conf"


def test_channel3_scripts_syntax():
    for script in (ENTRYPOINT, TEST_COMPOSE):
        result = subprocess.run(
            ["bash", "-n", str(script)], capture_output=True, text=True, timeout=30
        )
        assert result.returncode == 0, f"{script.name}: {result.stderr}"


def test_dockerfile_is_wheel_based_and_pins_musescore():
    text = DOCKERFILE.read_text()
    assert "ARG MSCORE_VERSION=" in text  # pinned MuseScore, downloaded at build time
    assert "pip wheel --no-deps" in text  # the wheel is built in a builder stage
    assert "COPY --from=wheel" in text  # the runtime stage installs the wheel, not the source
    assert "pip install --quiet /tmp/lemoncello-*.whl" in text
    # MuseScore stays a subprocess (GPL containment): installed as an AppImage binary.
    assert "mscore4.AppImage" in text
    assert "subprocess" in text
    # The companion postgres target: stock postgres:16 ships no contrib modules and
    # the M1 migration needs citext — without it the api container never migrates.
    # xvfb-run (used for the headless MuseScore conversion) needs xauth — with
    # --no-install-recommends it is not pulled in automatically.
    assert "xvfb xauth" in text
    # Debian 13 (trixie) is the reference distribution of the Docker channel.
    assert "FROM python:3.12-slim-trixie AS runtime" in text
    assert "FROM node:22-trixie-slim AS spa" in text
    assert "FROM postgres:16-trixie AS postgres" in text
    assert "postgresql-contrib-16" in text  # PGDG package name (not postgresql-16-contrib)
    # The default build target (last stage) must be the app image, not the postgres one.
    assert text.index("AS runtime") > text.index("AS postgres")
    assert 'CMD ["serve", "--host", "0.0.0.0", "--port", "8000"]' in text.split("AS postgres")[-1]


def test_compose_yaml_structure():
    import yaml

    compose = yaml.safe_load(COMPOSE.read_text())
    services = compose["services"]
    assert set(services) == {"api", "worker", "web", "postgres", "redis"}
    for svc in ("api", "worker", "web"):
        assert "lemoncello" in services[svc]["image"]
    # postgres uses the companion image (contrib/citext), not the stock postgres:16.
    assert "lemoncello-postgres" in services["postgres"]["image"]
    # The LXC layout is mirrored: /data bind mount + the env file at /etc/lemoncello.env.
    for svc in ("api", "worker"):
        assert "./data:/data" in services[svc]["volumes"]
        assert "./lemoncello.env:/etc/lemoncello.env:ro" in services[svc]["volumes"]
    # Healthchecks go through /health; the api port is never published.
    assert "/health" in services["api"]["healthcheck"]["test"][-1]
    assert "ports" not in services["api"]
    assert services["web"]["ports"] == ["${WEB_PORT:-8080}:8080"]
    assert services["api"]["depends_on"]["postgres"]["condition"] == "service_healthy"
    # api/worker start as root so the entrypoint can chown the /data bind mount,
    # then drop to the lemoncello user (setpriv) before running the app.
    for svc in ("api", "worker"):
        assert services[svc]["user"] == "0:0"


def test_nginx_site_proxies_api_and_serves_spa():
    text = NGINX_SITE.read_text()
    assert "listen 8080" in text
    # The api upstream goes through a variable + Docker's embedded DNS resolver, so
    # `nginx -t` passes at image build time (no static host resolution).
    assert "proxy_pass http://$api_backend;" in text
    assert "resolver 127.0.0.11" in text
    assert "root /opt/lemoncello/frontend" in text
    assert "text/javascript            js mjs" in text  # .mjs workers must load


def test_entrypoint_migrates_then_execs():
    text = ENTRYPOINT.read_text()
    assert "migrate" in text
    # app commands are subcommands of the lemoncello CLI, not standalone binaries
    assert 'exec "$LEMONCELLO" "$@"' in text
    assert 'exec "$@"' in text  # non-app commands (nginx) exec as-is
    # started as root (compose): chown the /data bind mount, then drop to lemoncello
    assert "setpriv --reuid lemoncello" in text
    assert "chown -R lemoncello:lemoncello /data" in text
