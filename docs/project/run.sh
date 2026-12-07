#!/usr/bin/env bash
set -e

echo "=========================================="
echo "  智学领航 CampusPath - 启动脚本"
echo "=========================================="

cd "$(dirname "$0")"

# 检查 Python
if ! command -v python3 &>/dev/null; then
    echo "[错误] 未检测到 python3，请先安装 Python 3.10+"
    exit 1
fi
echo "[1/4] Python $(python3 --version | cut -d' ' -f2)"

# 虚拟环境
if [ ! -d ".venv" ]; then
    echo "[2/4] 创建虚拟环境..."
    python3 -m venv .venv
else
    echo "[2/4] 虚拟环境已存在"
fi

source .venv/bin/activate

# 依赖
echo "[3/4] 安装依赖..."
pip install -q --upgrade pip
pip install -q -r requirements.txt
echo "      依赖就绪"

# 数据
if [ ! -f "campuspath.db" ]; then
    echo "[4/4] 生成演示数据..."
    python -m app.seed
else
    echo "[4/4] 数据库已存在"
fi

echo ""
echo "=========================================="
echo "  启动成功！访问 http://127.0.0.1:8000"
echo "  按 Ctrl+C 停止服务"
echo "=========================================="
echo ""

# 尝试自动打开浏览器
if command -v xdg-open &>/dev/null; then
    (sleep 3 && xdg-open http://127.0.0.1:8000) &
elif command -v open &>/dev/null; then
    (sleep 3 && open http://127.0.0.1:8000) &
fi

python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
