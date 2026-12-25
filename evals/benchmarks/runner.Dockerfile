# Benchmark-only sandbox image: the normal runner plus pandas, which DS-1000 and
# DABench are written for. Launched by the same DockerExecutor with the same
# containment settings. The product image is infra/docker/runner.Dockerfile.
#
# Python 3.11, not 3.12: DS-1000 expects pandas 1.5.3, which has no 3.12 wheel.
FROM python:3.11-slim-bookworm

RUN pip install --no-cache-dir --only-binary=:all: \
    "pandas==1.5.3" "numpy==1.26.4" "scipy==1.12.0" "scikit-learn==1.4.0" \
    "pyarrow==15.0.2" "polars==1.17.1" "pyyaml==6.0.1"

RUN groupadd --gid 10001 sandbox \
    && useradd --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin sandbox \
    && mkdir -p /sandbox /results /opt/crucible \
    && chown sandbox:sandbox /results

COPY infra/docker/runner/harness.py /opt/crucible/harness.py

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    CRUCIBLE_RESULTS_DIR=/results \
    CRUCIBLE_PROGRAM_PATH=/sandbox/program.py

USER 10001:10001
WORKDIR /results
ENTRYPOINT ["python", "-I", "-B", "/opt/crucible/harness.py"]
