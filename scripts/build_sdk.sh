#!/usr/bin/env bash
# 打包 skillify SDK
# 用法: ./scripts/build_sdk.sh [--clean] [--install]
#   --clean   打包前清理旧产物
#   --install 打包后安装到当前环境

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"
DIST_DIR="$PROJECT_DIR/dist"

CLEAN=false
INSTALL=false

for arg in "$@"; do
    case "$arg" in
        --clean)   CLEAN=true ;;
        --install) INSTALL=true ;;
        *)         echo "未知参数: $arg"; exit 1 ;;
    esac
done

echo "=== skillify SDK 打包 ==="

# 清理旧产物
if $CLEAN; then
    echo "[1/3] 清理旧产物..."
    rm -rf "$PROJECT_DIR/build" "$DIST_DIR" "$PROJECT_DIR/*.egg-info"
else
    echo "[1/3] 跳过清理"
fi

# 构建
echo "[2/3] 构建 wheel + sdist..."
cd "$PROJECT_DIR"
python -m build 2>&1 || {
    echo "build 模块缺失，尝试安装..."
    pip install build --quiet
    python -m build
}

# 展示产物
echo "[3/3] 构建完成，产物如下:"
ls -lh "$DIST_DIR"

# 可选安装
if $INSTALL; then
    echo ""
    echo "=== 安装到当前环境 ==="
    WHEEL=$(ls -t "$DIST_DIR"/skillify-*.whl 2>/dev/null | head -1)
    if [ -n "$WHEEL" ]; then
        pip install "$WHEEL" --force-reinstall --no-deps
        echo "已安装: $(basename "$WHEEL")"
    else
        echo "未找到 wheel 文件"
        exit 1
    fi
fi
