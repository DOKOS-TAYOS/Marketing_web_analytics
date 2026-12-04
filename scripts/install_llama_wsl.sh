#!/usr/bin/env bash
# Explicit one-time installation on Ubuntu/Debian WSL2. No model is downloaded.
set -euo pipefail

arch="${1:-auto}"
jobs="${2:-4}"
ref="${3:-c3e91d61a262592ee475a3f8fd4c48253a0e4432}"
add_repo="${4:-yes}"
root="$HOME/.local/share/mwa"
source_dir="$root/llama.cpp"
build_dir="$source_dir/build-mwa"
die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }

prepare_source() {
    local source_dir="$1" ref="$2"
    mkdir -p "$(dirname "$source_dir")"
    if [[ ! -d "$source_dir/.git" ]]; then
        [[ ! -e "$source_dir" ]] || die "Managed checkout path exists but is not a Git repository."
        git clone https://github.com/ggml-org/llama.cpp.git "$source_dir"
    fi
    [[ "$(git -C "$source_dir" config --get remote.origin.url)" == https://github.com/ggml-org/llama.cpp.git ]] || die "Unexpected origin in managed checkout."
    [[ -z "$(git -C "$source_dir" status --porcelain --untracked-files=no)" ]] || die "Managed checkout has local tracked modifications."
    git -C "$source_dir" fetch --no-tags origin "$ref"
    git -C "$source_dir" checkout --detach FETCH_HEAD
}

# Allow the checkout routine to be exercised without WSL, APT or a GPU.
if [[ "${BASH_SOURCE[0]}" != "$0" ]]; then return 0; fi

grep -qi microsoft /proc/sys/kernel/osrelease || die "Run this installer inside WSL2."
[[ -e /dev/dxg ]] || die "WSL cannot see the GPU. Update the Windows NVIDIA driver and WSL2."
command -v apt-get >/dev/null || die "This installer supports Ubuntu/Debian WSL distributions."
[[ "$jobs" =~ ^[0-9]+$ ]] && ((jobs >= 1 && jobs <= 32)) || die "Invalid build jobs."
[[ "$ref" =~ ^[A-Za-z0-9._/-]+$ && "$ref" != -* ]] || die "Invalid source revision."
smi="$(command -v nvidia-smi || true)"
[[ -n "$smi" ]] || smi=/usr/lib/wsl/lib/nvidia-smi
"$smi" -L || die "Install or update the NVIDIA Windows driver; do not install a Linux GPU driver."

if [[ "$arch" == auto ]]; then
    caps="$("$smi" --query-gpu=compute_cap --format=csv,noheader 2>/dev/null || true)"
    names="$("$smi" --query-gpu=name --format=csv,noheader 2>/dev/null || true)"
    arch=""
    if grep -Eq '^[[:space:]]*8\.9[[:space:]]*$' <<< "$caps" || grep -Eq 'RTX 40[0-9]{2}' <<< "$names"; then arch=89; fi
    if grep -Eq '^[[:space:]]*12\.0[[:space:]]*$' <<< "$caps" || grep -Eq 'RTX 50[0-9]{2}' <<< "$names"; then
        arch="${arch:+$arch;}120"
    fi
fi
case "$arch" in 89|120|'89;120') ;; *) die "Cannot detect an RTX 40/50 architecture; choose 89 or 120 explicitly." ;; esac
printf 'CUDA architectures: %s\n' "$arch"

sudo apt-get update
sudo apt-get install -y --no-install-recommends git build-essential cmake python3 ca-certificates curl libssl-dev libcurl4-openssl-dev

find_nvcc() {
    local candidate
    for candidate in /usr/local/cuda/bin/nvcc /usr/local/cuda-*/bin/nvcc /usr/bin/nvcc; do
        [[ -x "$candidate" ]] || continue
        local supported
        supported="$("$candidate" --list-gpu-code 2>/dev/null || true)"
        local ok=1 code
        for code in $(tr ';' ' ' <<< "$arch"); do
            grep -Fxq "sm_$code" <<< "$supported" || ok=0
        done
        if ((ok)); then printf '%s\n' "$candidate"; return 0; fi
    done
    candidate="$(command -v nvcc || true)"
    if [[ -n "$candidate" ]]; then
        local supported code
        supported="$("$candidate" --list-gpu-code 2>/dev/null || true)"
        for code in $(tr ';' ' ' <<< "$arch"); do
            grep -Fxq "sm_$code" <<< "$supported" || return 1
        done
        printf '%s\n' "$candidate"
        return 0
    fi
    return 1
}

choose_toolkit() {
    local packages candidate version major minor driver_cuda
    driver_cuda="$("$smi" | sed -nE 's/.*CUDA Version: ([0-9]+\.[0-9]+).*/\1/p' | head -n1)"
    packages="$(apt-cache pkgnames | grep -E '^cuda-toolkit-[0-9]+-[0-9]+$' | sort -Vr || true)"
    while IFS= read -r candidate; do
        [[ -n "$candidate" ]] || continue
        version="${candidate#cuda-toolkit-}"
        major="${version%-*}"; minor="${version#*-}"
        # Prefer modern compiler and do not select a toolkit newer than the
        # version advertised by the Windows driver, when available.
        if ((major < 12 || (major == 12 && minor < 8))); then continue; fi
        if [[ -n "$driver_cuda" ]] && ! dpkg --compare-versions "$major.$minor" le "$driver_cuda"; then continue; fi
        if apt-cache policy "$candidate" | grep -Eq 'Candidate: [^ (]'; then printf '%s\n' "$candidate"; return 0; fi
    done <<< "$packages"
    return 1
}
install_toolkit() {
    local package="$1" plan
    plan="$(apt-get -s install --no-install-recommends "$package")" || die "Cannot resolve Toolkit dependencies."
    if grep -Eq '^Inst (cuda-drivers|nvidia-driver|nvidia-dkms|linux-modules-nvidia|nvidia-kernel)' <<< "$plan"; then
        die "APT proposes Linux GPU drivers. Use NVIDIA's WSL Toolkit-only installation instructions."
    fi
    sudo apt-get install -y --no-install-recommends "$package"
}
nvcc="$(find_nvcc || true)"
if [[ -z "$nvcc" ]]; then
    package="$(choose_toolkit || true)"
    if [[ -z "$package" && "$add_repo" == yes ]]; then
        # Explicit invocation of this installer permits adding the official
        # Toolkit repository. No third-party source or Linux driver is added.
        . /etc/os-release
        case "$ID:$VERSION_ID:$(dpkg --print-architecture)" in
            ubuntu:22.04:amd64) distro=ubuntu2204 ;;
            ubuntu:24.04:amd64) distro=ubuntu2404 ;;
            ubuntu:26.04:amd64) distro=ubuntu2604 ;;
            debian:12:amd64) distro=debian12 ;;
            debian:13:amd64) distro=debian13 ;;
            *) distro="" ;;
        esac
        if [[ -n "$distro" ]]; then
            printf 'Adding official NVIDIA Toolkit repository for %s.\n' "$distro"
            keydir="$(mktemp -d)"
            trap 'rm -rf -- "$keydir"' EXIT
            curl --fail --silent --show-error --location --proto '=https' --proto-redir '=https' \
                "https://developer.download.nvidia.com/compute/cuda/repos/$distro/x86_64/cuda-keyring_1.1-1_all.deb" \
                -o "$keydir/cuda-keyring.deb"
            sudo dpkg -i "$keydir/cuda-keyring.deb"
            sudo apt-get update
            package="$(choose_toolkit || true)"
        fi
    fi
    if [[ -z "$package" && "$arch" != *120* ]]; then package=nvidia-cuda-toolkit; fi
    if [[ -n "$package" ]]; then
        install_toolkit "$package"
        nvcc="$(find_nvcc || true)"
    fi
fi
[[ -n "$nvcc" ]] || die "No compiler supports $arch. RTX 50 needs CUDA 12.8+; configure NVIDIA's official Toolkit-only repository for your distro and rerun. https://docs.nvidia.com/cuda/wsl-user-guide/index.html"
"$nvcc" --version

prepare_source "$source_dir" "$ref"
# Select a compatible architecture and compiler explicitly, not the Windows GPU driver.
cmake -S "$source_dir" -B "$build_dir" -DCMAKE_BUILD_TYPE=Release \
    -DGGML_CUDA=ON "-DCMAKE_CUDA_ARCHITECTURES=$arch" \
    "-DCMAKE_CUDA_COMPILER=$nvcc" -DLLAMA_BUILD_TESTS=OFF -DLLAMA_BUILD_EXAMPLES=OFF
cmake --build "$build_dir" --config Release --target llama-server -j "$jobs"
server="$build_dir/bin/llama-server"
[[ -x "$server" ]] || die "llama-server was not built."
devices="$("$server" --list-devices 2>&1)" || die "llama-server failed GPU enumeration."
printf '%s\n' "$devices"
grep -Eq 'CUDA[0-9]+:' <<< "$devices" || die "The compiled server does not expose a CUDA device."
printf 'Ready: %s\nRevision: %s\n' "$server" "$(git -C "$source_dir" rev-parse HEAD)"
printf 'No server started or model downloaded. The application loads the configured GGUF on the first local request.\n'
