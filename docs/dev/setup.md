# Development environment setup

**Recommended: Ubuntu 24.04 LTS or 26.04 LTS** — all commands below are written and tested
for it. For the production deployment model, see the
README and [publication_channels.md](publication_channels.md).

## 1. System packages

```bash
sudo apt update
sudo apt install -y \
  build-essential git curl ca-certificates python3 python3-venv python3-pip \
  postgresql postgresql-contrib redis-server \
  xvfb poppler-utils file \
  libgl1 libfontconfig1 libopengl0 libnss3 libatomic1 \
  fuse3
# 64-bit time_t renames: package names carry a t64 suffix from Ubuntu 24.10+ —
# try the t64 name first, fall back to the old one
sudo apt install -y libmagic1t64  || sudo apt install -y libmagic1    # MIME detection (python-magic)
sudo apt install -y libasound2t64 || sudo apt install -y libasound2   # MuseScore needs ALSA even headless
sudo apt install -y libfuse2t64   || sudo apt install -y libfuse2     # AppImage mount library
# Runtime libraries of the MuseScore AppImage when it runs --appimage-extract-and-run
# (no working FUSE, e.g. WSL2):
sudo apt install -y libegl1 libxkbcommon0 libdbus-1-3
sudo apt install -y libglib2.0-0t64    || sudo apt install -y libglib2.0-0
sudo apt install -y libpipewire-0.3-0t64 || sudo apt install -y libpipewire-0.3-0
```

- PostgreSQL (API) and Redis (Celery broker) run as plain system services — no Docker.
- `xvfb` runs MuseScore 4 headless (`xvfb-run -a`); `poppler-utils` (`pdftoppm`) renders
  score thumbnails; `libmagic` validates upload MIME types; `postgresql-contrib` provides
  the `citext` extension used by the schema and the test suite.
- `fuse3` provides the `fusermount` binary needed to mount AppImages. In WSL2 the
  `/dev/fuse` node can exist while `fusermount` is still missing: without `fuse3` the
  AppImage cannot mount and the app's `--appimage-extract-and-run` fallback does not
  trigger — conversion then fails with `open dir error: No such file or directory`.
- In WSL2 without working FUSE, the app runs the AppImage with
  `--appimage-extract-and-run` automatically — no action needed.

## 2. Python: uv + project environment

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
exec $SHELL                 # or open a new terminal: the installer adds uv to PATH
uv python install 3.12      # project Python (requires-python >= 3.12); the distro Python
                            # is only a bootstrap — uv manages 3.12 itself
cd /path/to/lemoncello      # the repository
uv sync                     # creates .venv and installs dependencies from the lockfile
```

## 3. Frontend: Node.js + pnpm

```bash
curl -fsSL https://raw.githubusercontent.com/nvm-sh/nvm/v0.40.1/install.sh | bash
export NVM_DIR="$HOME/.nvm" && [ -s "$NVM_DIR/nvm.sh" ] && . "$NVM_DIR/nvm.sh"   # load nvm in the CURRENT shell
nvm install --lts && nvm alias default 'lts/*'   # Node 20+ (22 LTS recommended)
npm install -g pnpm
cd frontend && pnpm install
```

## 4. MuseScore 4 (conversion pipeline)

MuseScore always runs as a subprocess, never linked as a library (GPL containment).
Never `apt install musescore`: distro repos only ship MuseScore 2/3, which cannot read
MuseScore 4 files.

```bash
# Download INSIDE the Linux filesystem (not /mnt/c: no executable bit there)
wget -O ~/mscore4.AppImage https://github.com/musescore/MuseScore/releases/download/v4.7.7/MuseScore-Studio-4.7.7.261109195-x86_64.AppImage
chmod +x ~/mscore4.AppImage
sudo mv ~/mscore4.AppImage /usr/local/bin/mscore4.AppImage   # fixed path (production);
                                                             # in dev, ~/.local/bin + MSCORE_PATH also works
```

Verify headless conversion with a **real score file** (from a clean shell — a VSCode
terminal leaks `LD_LIBRARY_PATH` into the AppImage and breaks it with `GLIBCXX` errors):

```bash
xvfb-run -a /usr/local/bin/mscore4.AppImage --version     # prints "MuseScore4 4.x.y"
xvfb-run -a /usr/local/bin/mscore4.AppImage -o /tmp/test.mxl path/to/a/real.mscz
file /tmp/test.mxl                                        # must report "Zip archive data" (.mxl is a ZIP)
# WSL2 without FUSE: add --appimage-extract-and-run to both commands
# (the app appends it automatically for the conversion worker — these manual checks don't)
```

The MuseScore 4 CLI **fails silently** on a missing/unreadable input: always check the
output file exists, not the exit code.

## 5. Soundfont (notation player audio)

Soundfonts are not shipped with the app (size/licensing). Use a **mono SF2** — the SF3
files inside MuseScore load but stay silent (alphaSynth only plays mono samples):

```bash
mkdir -p ~/.local/share/soundfonts
wget -O ~/.local/share/soundfonts/GeneralUserGS.sf2 https://raw.githubusercontent.com/mrbumpy409/GeneralUser-GS/main/GeneralUser-GS.sf2
# (the project's official repository is github.com/mrbumpy409/GeneralUser-GS — verify the
#  download: `head -c4 file.sf2` must print RIFF)
```

Without a soundfont the player still renders scores but stays silent.

## 6. Local services, database, storage

```bash
sudo systemctl enable --now postgresql redis-server 2>/dev/null \
  || { sudo service postgresql start && sudo service redis-server start; }
# WSL without systemd ([boot] systemd=true missing from %UserProfile%\.wslconfig):
# the `service` fallback starts both daemons for this session
# (Ubuntu 24.04 ships PostgreSQL 16, 26.04 ships 17+ — both work with the schema)
sudo -u postgres psql -c "CREATE USER lemoncello WITH PASSWORD 'lemoncello';" \
                     -c "CREATE DATABASE lemoncello OWNER lemoncello;" \
                     -c "CREATE DATABASE lemoncello_test OWNER lemoncello;"   # dedicated test database (pytest)
sudo mkdir -p /data && sudo chown "$USER" /data    # score storage (or point DATA_DIR elsewhere in .env)
```

## 7. Configuration (.env) and migrations

```bash
cd /path/to/lemoncello
cp .env.example .env
cat >> .env <<EOF
MSCORE_PATH=/usr/local/bin/mscore4.AppImage
SOUNDFONTS_DIR=/home/$USER/.local/share/soundfonts
EOF
# .env values are literal: absolute paths only, no ~ or $VAR expansion
uv run alembic upgrade head
```

## 8. Run the app

Three terminals:

```bash
uv run uvicorn lemoncello.api:app --reload --host 127.0.0.1 --port 8000   # API — Swagger UI at http://localhost:8000/docs
uv run celery -A lemoncello.worker worker --loglevel=info                  # conversion worker
cd frontend && pnpm dev                                                    # UI at http://localhost:5173
```

Quality gate (must all pass): `uv run ruff check && uv run ruff format --check && uv run pytest`
(tests run on the dedicated `lemoncello_test` database, created in step 6) and
`cd frontend && pnpm build`.

API service and frontend run on localhost only and can be tested through <http://localhost:8000/docs> and <http://localhost:5173>.