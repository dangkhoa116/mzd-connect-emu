# Copy to local/env.sh and adapt paths. Source it from the repository root.
export CMU_FIRMWARE_ROOT=/absolute/path/to/extracted-firmware-root
export CMU_MESA_ROOT="$PWD/local/mesa-root"
export CMU_HMI_DIR=/absolute/path/to/widget/hmi
# Optional real map-derived QL13 replay; default is the small synthetic example.
# export CMU_FEED=/absolute/path/to/ql13-feed.json
export QEMU_ARM=qemu-arm
export RUN_DIR="$PWD/runs/latest"
