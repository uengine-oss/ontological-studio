#!/usr/bin/env bash
# Rust + cargo-pgrx, installed under .cache/ (project-local).
set -euo pipefail
source "$(dirname "$0")/env.sh"
mkdir -p "$CACHE/dl"
if [ ! -x "$CARGO_HOME/bin/cargo" ]; then
  [ -x "$CACHE/dl/rustup-init" ] || { curl -sSfL -o "$CACHE/dl/rustup-init" https://static.rust-lang.org/rustup/dist/$([ "$HOST_ARCH" = arm64 ] || [ "$HOST_ARCH" = aarch64 ] && echo aarch64 || echo x86_64)-$([ "$HOST_OS" = Linux ] && echo unknown-linux-gnu || echo apple-darwin)/rustup-init; chmod +x "$CACHE/dl/rustup-init"; }
  "$CACHE/dl/rustup-init" -y --no-modify-path --profile minimal --default-toolchain stable
fi
if ! cargo pgrx --version 2>/dev/null | grep -q 0.19.2; then
  cargo install cargo-pgrx --version 0.19.2 --locked
fi
cargo --version; cargo pgrx --version
