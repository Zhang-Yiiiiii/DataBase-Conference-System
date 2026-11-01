"""在同一端口提供已构建前端和后端接口，适合本机课程演示。"""
import os
from pathlib import Path
import sys

import uvicorn
from fastapi.staticfiles import StaticFiles

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))

# 页面和接口同源，浏览器通过相对地址访问 /api。
os.environ.setdefault('CONFERENCE_ORIGINS', 'http://127.0.0.1:8080,http://localhost:8080')
os.environ.setdefault('CONFERENCE_PUBLIC_URL', 'http://127.0.0.1:8080')
from app.main import app

frontend = ROOT / 'frontend/dist'
if not (frontend / 'index.html').is_file():
    raise RuntimeError('请先在 frontend 目录执行 npm run build')
app.mount('/', StaticFiles(directory=frontend, html=True), name='frontend')

if __name__ == '__main__':
    uvicorn.run(app, host='127.0.0.1', port=8080)
