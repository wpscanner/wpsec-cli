# syntax=docker/dockerfile:1
# Alpine, not Debian slim: the CLI's dependencies are pure Python, and on 2026-12-20 the slim
# image still carried 51 HIGH findings with no Debian fix (util-linux, sqlite, systemd libs,
# ncurses, perl-base) after a full upgrade, where this image scans clean at under half the size.
FROM python:3-alpine

LABEL org.opencontainers.image.title="wpsec-cli" \
      org.opencontainers.image.description="Command-line client for the WPSec WordPress security scanning API" \
      org.opencontainers.image.source="https://github.com/wpscanner/wpsec-cli" \
      org.opencontainers.image.licenses="MIT"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_ROOT_USER_ACTION=ignore

# Alpine security updates on every build. The python base is rebuilt only when Docker Hub
# rebuilds it, so a fix can wait days for it (the 0.7.1 image carried 68 findings that already
# had a fix). Build with --pull --no-cache, or this layer is reused from an older build and the
# image stops taking updates.
RUN apk upgrade --no-cache

WORKDIR /usr/src/app

# Install the dependencies, then remove pip. The CLI does not use it at runtime, and pip's
# vendored copies of urllib3, msgpack and pkg_resources are what image scanners flag here
# (it lists them in pip/_vendor/bom.cdx.json); the bundled ensurepip wheel carries the same.
COPY requirements.txt ./
RUN pip install -r requirements.txt \
    && pip uninstall -y pip \
    && rm -f /usr/local/lib/python3*/ensurepip/_bundled/*.whl

# Root-owned and world-readable: the CLI user can run the code but not change it.
COPY wpsec-cli.py ./

# Non-root user with a fixed uid (so runAsNonRoot can verify it) and no login shell. /work is
# its home and working directory: `-o report.json` lands there, so mount a host directory on it
# to keep reports. No setuid or setgid files: each is a way from this user to root inside the
# container, and nothing here uses them. Strip after the upgrade above, which can reinstall
# them with the bit set, and fail the build if one survives.
RUN addgroup -S -g 10001 appuser \
    && adduser -S -D -H -u 10001 -G appuser -h /work -s /sbin/nologin appuser \
    && install -d -o appuser -g appuser -m 0755 /work \
    && find / -xdev -perm /6000 -type f -exec chmod a-s {} + \
    && test -z "$(find / -xdev -perm /6000 -type f)"

WORKDIR /work
USER 10001:10001

ENTRYPOINT [ "python", "/usr/src/app/wpsec-cli.py" ]
