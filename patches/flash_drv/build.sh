#!/usr/bin/env bash
set -euo pipefail
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

clang -c -target arm-linux-gnueabi -marm -march=armv7-a -mfloat-abi=soft -mlong-calls \
    -fno-pic -fno-pie -fno-stack-protector -fno-exceptions -fno-unwind-tables -fno-asynchronous-unwind-tables \
    -fno-common -ffreestanding -nostdlib -O2 -Wall -Wextra \
    "$DIR/n7000_flash.c" -o "$DIR/n7000_flash.ko"

llvm-objcopy --remove-section=.ARM.exidx --remove-section=.rel.ARM.exidx "$DIR/n7000_flash.ko"
echo "Built $DIR/n7000_flash.ko ($(stat -c%s "$DIR/n7000_flash.ko") bytes)"
