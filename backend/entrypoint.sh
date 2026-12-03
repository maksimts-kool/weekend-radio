#!/bin/sh
set -e
as_radio() { setpriv --reuid=radio --regid=radio --init-groups "$@"; }

if [ "$(id -u)" = "0" ]; then
  # The shared volume may have been created empty by another container.
  mkdir -p /data
  find /data -maxdepth 3 ! -user radio -exec chown radio:radio {} + 2>/dev/null || true
  chmod 755 /data
fi

# YouTube changes often; a stale yt-dlp is the most common reason downloads fail.
if [ "${YTDLP_AUTO_UPDATE:-true}" = "true" ]; then
  echo "[entrypoint] updating yt-dlp…"
  if [ "$(id -u)" = "0" ]; then
    as_radio pip install --user --quiet -U "yt-dlp[default]" bgutil-ytdlp-pot-provider || echo "[entrypoint] yt-dlp update failed, using the bundled version"
  else
    pip install --user --quiet -U "yt-dlp[default]" bgutil-ytdlp-pot-provider || echo "[entrypoint] yt-dlp update failed, using the bundled version"
  fi
fi

if [ "$(id -u)" = "0" ]; then
  exec setpriv --reuid=radio --regid=radio --init-groups "$@"
fi
exec "$@"
