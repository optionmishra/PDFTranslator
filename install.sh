#!/usr/bin/env bash
#
# Installs pdf-translate so any process on this box can run it — including a
# bun service that spawns it. Sets up: Python 3.14 via uv, the locked dependency
# set, a Devanagari-capable Noto face, and a console script on the system PATH.
#
#   git clone <repo> && cd PDFTranslator && ./install.sh
#
# Run it as your normal user, not as root: only the package-manager and PATH
# steps sudo, so the venv and uv stay under your own home.
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV="$REPO/.venv"

say() { printf '\n\033[1m==> %s\033[0m\n' "$*"; }
die() { printf '\033[31merror: %s\033[0m\n' "$*" >&2; exit 1; }

if [ "$(id -u)" -eq 0 ]; then
    SUDO=""
else
    command -v sudo >/dev/null || die "sudo is required to install system packages and the PATH symlink"
    SUDO="sudo"
fi

# ---------------------------------------------------------------- packages
say "System packages"
# PyMuPDF ships its own MuPDF, so fonts are the only real system dependency.
ID="$(. /etc/os-release 2>/dev/null && echo "$ID" || echo unknown)"
case "$ID" in
    debian|ubuntu)
        $SUDO apt-get update -qq
        $SUDO apt-get install -y --no-install-recommends fonts-noto-core ca-certificates curl
        ;;
    arch|manjaro)
        $SUDO pacman -Syu --noconfirm --needed noto-fonts curl
        ;;
    *)
        echo "unrecognised distro '$ID' — skipping system packages."
        echo "install a Noto family covering your target script, then re-run."
        ;;
esac

# ---------------------------------------------------------------------- uv
say "uv"
if ! command -v uv >/dev/null; then
    curl -LsSf https://astral.sh/uv/install.sh | sh
    export PATH="$HOME/.local/bin:$PATH"
fi
command -v uv >/dev/null || die "uv not on PATH after install (expected $HOME/.local/bin/uv)"

say "CPython 3.14"
uv python install 3.14

# --------------------------------------------------------------- deps
# Editable on purpose: fonts.py finds the bundled Noto faces by walking two
# levels up from its own __file__, which only lands on the repo root when the
# package is installed editable. --no-editable would break every render.
say "Dependencies (from uv.lock)"
uv sync --frozen
[ -x "$VENV/bin/pdf-translate" ] || die "console script missing at $VENV/bin/pdf-translate"

# ---------------------------------------------------------------- fonts
say "Fallback font"
FONTS=""
for candidate in \
    /usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf \
    /usr/share/fonts/noto/NotoSansDevanagari-Regular.ttf \
    /usr/share/fonts/TTF/NotoSansDevanagari-Regular.ttf; do
    [ -f "$candidate" ] && FONTS="${FONTS:+$FONTS:}$candidate"
done
# fonts.py only warns on a bad NOTO_FONT_PATH, so a missing face would surface
# much later as blank boxes in the output PDF. Fail here instead.
[ -n "$FONTS" ] || die "no NotoSansDevanagari-Regular.ttf found — Hindi, Marathi, Nepali and friends would render as tofu. Install fonts-noto-core (Debian/Ubuntu) or noto-fonts (Arch) and re-run."
echo "    $FONTS"

# ----------------------------------------------------------------- PATH
# A symlink in /usr/local/bin beats anything in a shell rc file: a bun service
# started by systemd does not source one, and this lands on the default PATH.
say "Console script on PATH"
$SUDO ln -sf "$VENV/bin/pdf-translate" /usr/local/bin/pdf-translate

# Non-secret settings only. The API key stays the caller's business.
say "Environment file"
cat >"$REPO/pdf-translate.env" <<EOF
NOTO_FONT_PATH=$FONTS
EOF
echo "    $REPO/pdf-translate.env"

# ---------------------------------------------------------------- verify
# Run from / on purpose: proves the editable install resolves the bundled faces
# from the repo rather than from the current directory, which is what a bun
# service spawning this from an unrelated cwd will hit.
say "Verify"
if ! out=$(cd / && NOTO_FONT_PATH="$FONTS" "$VENV/bin/python" -c '
from pdftranslator.fonts import FontBook
faces = FontBook()
extra = len(faces._faces[False]) - 1
assert extra, "NOTO_FONT_PATH face was not picked up"
print(f"    bundled {faces.sans_path.name} + {extra} fallback face(s)")
' 2>&1); then
    echo "$out" >&2
    die "font check failed"
fi
echo "$out" | grep -v 'deprecated' || true

pdf-translate --help >/dev/null
echo "    pdf-translate resolves on PATH"

# ------------------------------------------------------------------ done
say "Done"
cat <<EOF
Your bun app now needs only:

    import { spawn } from "bun";
    const proc = spawn(["pdf-translate", "-i", in, "-o", out, "-t", lang,
                        "--cache-dir", "/var/cache/pdf-translate"], {
      env: { ...process.env, NOTO_FONT_PATH: "$FONTS" },
    });

  - OPENROUTER_API_KEY (or your provider's key) must be in that env.
  - --cache-dir is optional; the default .translation_cache/ lands in whatever
    cwd the service has. Point it somewhere stable so reruns hit the cache.
  - Bun loads the env file with: bun --env-file $REPO/pdf-translate.env
EOF