#!/bin/bash
# SPDX-FileCopyrightText: (C) 2026 Intel Corporation
# SPDX-License-Identifier: Apache-2.0
#
# Entrypoint for openvino/model_server: serves the model in configs/model-config.yaml
# (vision-language) on :8004 with the OpenAI-compatible API (/v3/chat/completions). The model is
# pulled from Hugging Face into /models (the host's models/vision-language) when it is not there.
# `download` pulls the model and exits (`make download-models`).
set -euo pipefail

CONFIG="${MODEL_CONFIG:-/configs/model-config.yaml}"

# The OVMS image has no Python: read the section's top-level keys with awk.
setting() {
    awk -v key="$1" '
        /^[^[:space:]#][^:]*:/ { in_section = ($0 ~ /^vision-language:/); next }
        in_section && $0 ~ "^  " key ":" {
            sub("^  " key ":[[:space:]]*", ""); sub(/[[:space:]]+#.*$/, ""); gsub(/^"|"$/, ""); print; exit
        }' "$CONFIG"
}

[ -r "$CONFIG" ] || { echo "model config: cannot read $CONFIG" >&2; exit 1; }
MODEL="$(setting model)"
DEVICE="$(setting device)"
CACHE_SIZE="$(setting cache_size)"
for required in MODEL DEVICE; do
    [ -n "${!required}" ] || { echo "model config: 'vision-language.${required,,}' is empty in $CONFIG" >&2; exit 1; }
done
echo "vision-language: model=$MODEL device=$DEVICE cache_size=${CACHE_SIZE:-0}"

source_args=(--source_model "$MODEL" --model_repository_path /models --task text_generation --pipeline_type VLM)

if [ "${1:-}" = download ]; then
    exec /ovms/bin/ovms --pull "${source_args[@]}"
fi

exec /ovms/bin/ovms \
    "${source_args[@]}" \
    --model_name "$MODEL" \
    --target_device "$DEVICE" \
    --cache_size "${CACHE_SIZE:-0}" \
    --rest_port 8004 \
    --rest_bind_address 0.0.0.0 \
    --log_level INFO
