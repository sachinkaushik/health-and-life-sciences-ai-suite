
FROM scratch AS ecg-driver-packages
FROM python:3.12-slim AS ecg-dependencies

ARG HTTP_PROXY
ARG HTTPS_PROXY
ARG NO_PROXY

WORKDIR /app

# ----------------------------------------------------------------------------
# System dependencies (OpenVINO + OpenCV GPU requirements)
# ----------------------------------------------------------------------------
RUN apt-get update && apt-get install -y --no-install-recommends \
    libglib2.0-0 \
    libsm6 \
    libxext6 \
    libxrender1 \
    libgomp1 \
    libgl1 \
    libnuma1 \
    ocl-icd-libopencl1 \
    curl \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# ----------------------------------------------------------------------------
# Install Python dependencies
# ----------------------------------------------------------------------------
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Intel NPU user-space drivers (linux-npu-driver + Level Zero)
COPY ./scripts/install_ubuntu_npu_drivers.sh /tmp/install_npu_drivers.sh
RUN chmod +x /tmp/install_npu_drivers.sh
RUN /tmp/install_npu_drivers.sh

RUN apt-get clean && rm -rf /tmp/install_npu_drivers.sh && rm -rf /var/lib/apt/lists/* && rm -rf /tmp/* && rm -rf /root/.cachetmp/*

# Per-model inference latency library from performance-tools (pip needs git for a git+https source).
ARG INFERENCE_METRICS_SOURCE=git+https://github.com/intel-retail/performance-tools.git@main#subdirectory=inference-metrics
RUN apt-get update && apt-get install -y --no-install-recommends git \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir "${INFERENCE_METRICS_SOURCE}"

FROM ecg-dependencies
ARG INSTALL_DRIVER_VERSION="26.27.39122"
RUN --mount=type=bind,source=scripts/install_ubuntu_gpu_drivers.sh,target=/run/install_gpu_drivers.sh \
    --mount=type=bind,from=ecg-driver-packages,target=/opt/ecg-driver-packages \
    bash /run/install_gpu_drivers.sh && \
    if [ "$INSTALL_DRIVER_VERSION" = "26.27.39122" ]; then \
        for package in intel-opencl-icd libze-intel-gpu1; do \
            test "$(dpkg-query -W -f='${db:Status-Status}' "$package")" = installed || exit 1; \
        done; \
    fi

# ----------------------------------------------------------------------------
# Copy application code
# ----------------------------------------------------------------------------
COPY . .

ENV PYTHONPATH=/app

EXPOSE 8000

# ----------------------------------------------------------------------------
# Healthcheck
# ----------------------------------------------------------------------------
HEALTHCHECK --interval=30s --timeout=10s --start-period=5s --retries=3 \
    CMD curl -f http://localhost:8000/health || exit 1

# ----------------------------------------------------------------------------
# Run app
# ----------------------------------------------------------------------------
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000"]