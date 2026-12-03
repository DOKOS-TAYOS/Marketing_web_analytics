# Internal development image. No model or corporate datasets are included.
FROM python:3.13-slim-trixie@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7 AS build
WORKDIR /src
COPY pyproject.toml setup.py MANIFEST.in README.md THIRD_PARTY_NOTICES.md constraints-linux-py313.txt ./
COPY marketing_web_analytics ./marketing_web_analytics
COPY web ./web
RUN python -m pip wheel --no-cache-dir --constraint constraints-linux-py313.txt --wheel-dir /wheels ".[server,ai,intelligence]"

FROM python:3.13-slim-trixie@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HOME=/tmp \
    OMP_NUM_THREADS=2 OPENBLAS_NUM_THREADS=2 MKL_NUM_THREADS=2
# Install the Debian fix for CVE-2026-124851 while the pinned base lacks it.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libzstd1=1.5.7+dfsg-1+deb13u1 \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 10001 mwa \
    && useradd --uid 10001 --gid mwa --no-create-home --shell /usr/sbin/nologin mwa
COPY --from=build /wheels /wheels
RUN python -m pip install --no-cache-dir --no-index --find-links=/wheels "marketing-web-analytics[server,ai,intelligence]" \
    && python -m pip check \
    && python -m pip uninstall --yes --root-user-action=ignore pip \
    && rm -rf /wheels /usr/local/lib/python3.13/ensurepip/_bundled
WORKDIR /app
USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 CMD ["python","-c","import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health',timeout=3).close()"]
ENTRYPOINT ["python","-m","marketing_web_analytics.server.app"]
CMD ["--config","/config/server.toml","--container"]
