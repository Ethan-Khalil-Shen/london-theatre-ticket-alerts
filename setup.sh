#!/usr/bin/env bash
# 一键安装（macOS）：把 uv、Python 和程序要用的库都装进本文件夹：
#   .tools/  uv、Python、下载缓存
#   .venv/   程序的 Python 环境
# 不往系统里装任何东西。可以重复运行；移动或改名文件夹之后要再运行一次。
set -euo pipefail

cd "$(dirname "$0")"
ROOT="$(pwd)"

UV_VERSION="0.13.10"
case "$(uname -m)" in
  arm64)
    UV_TARGET="aarch64-apple-darwin"
    UV_SHA256="e419bf07533bdbf48795fc793601c834dd79db57a8c49ce8e25cfe3a8639958d"
    ;;
  x86_64)
    UV_TARGET="x86_64-apple-darwin"
    UV_SHA256="153e03197588204c04fc4c81cc4bafbfa4280222a385e4ee36a87aeec0ae63b4"
    ;;
  *)
    echo "不支持这种芯片：$(uname -m)" >&2
    exit 1
    ;;
esac

TOOLS="$ROOT/.tools"
UV_DIR="$TOOLS/uv-$UV_VERSION"
UV="$UV_DIR/uv"

# 让 uv 下载的 Python、缓存和环境全部留在本文件夹里。
# Python 版本由 .python-version 指定（环境变量优先于电脑上别处的 uv 设置）。
export UV_CACHE_DIR="$TOOLS/uv-cache"
export UV_PYTHON_INSTALL_DIR="$TOOLS/python"
export UV_PYTHON_BIN_DIR="$TOOLS/python-bin"
export UV_PYTHON_PREFERENCE="only-managed"
export UV_PROJECT_ENVIRONMENT="$ROOT/.venv"

if [ ! -x "$UV" ]; then
  if [ -e "$UV_DIR" ]; then
    echo "$UV_DIR 已经存在，但里面没有 uv，可能是上次没装完。请先检查这个文件夹。" >&2
    exit 1
  fi
  echo "== 下载 uv $UV_VERSION =="
  mkdir -p "$TOOLS/downloads"
  ARCHIVE="$TOOLS/downloads/uv-$UV_VERSION-$UV_TARGET.tar.gz"
  if [ ! -f "$ARCHIVE" ]; then
    PART="$ARCHIVE.part.$$"
    curl -fL --retry 3 -o "$PART" \
      "https://github.com/astral-sh/uv/releases/download/$UV_VERSION/uv-$UV_TARGET.tar.gz"
    echo "$UV_SHA256  $PART" | shasum -a 256 -c -
    mv "$PART" "$ARCHIVE"
  fi
  echo "$UV_SHA256  $ARCHIVE" | shasum -a 256 -c -
  STAGE="$UV_DIR.part.$$"
  mkdir "$STAGE"
  tar -xzf "$ARCHIVE" -C "$STAGE" --strip-components 1
  mv "$STAGE" "$UV_DIR"
fi
"$UV" --version

echo "== 安装 Python 和程序要用的库 =="
"$UV" sync

echo "== 检查配置 =="
"$ROOT/.venv/bin/python" -m ticketbot validate

echo
echo "安装完成。下一步："
echo "  1. 手机装 ntfy App，订阅 config/settings.toml 里的 topic"
echo "  2. ./run.sh test-notify   发一条测试通知"
echo "  3. ./run.sh               开始运行（Ctrl+C 停止）"
