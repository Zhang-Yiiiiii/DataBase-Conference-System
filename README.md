# 学术会议系统

支持多场会议的征稿、论文提交、审稿人分配、匿名评审、作者回复、录用与定稿，以及会议日程和参会报名。

## 快速启动

首次运行请先完成[首次配置](#首次配置)。日常使用时，确认 openGauss 已启动，在项目根目录打开两个 PowerShell 终端。

**终端一 · 启动后端**

```powershell
.\backend\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --reload
```

**终端二 · 启动前端**

```powershell
npm.cmd --prefix frontend run dev
```

打开 [会议系统](http://127.0.0.1:5173) 登录。平台管理员可在「平台管理」中创建会议并指定会议管理员。

- [接口文档](http://127.0.0.1:8000/docs) 可查看和调试后端接口。
- [健康检查](http://127.0.0.1:8000/api/health) 返回 `200` 表示后端可连接数据库并读取用户表。

停止服务时，在两个终端分别按 `Ctrl+C`。

## 首次配置

准备 Python 3.12、Node.js 22.12 或更高版本，以及运行中的 openGauss 7.0（A 兼容模式）。以下命令均在项目根目录执行。

### 1. 安装依赖

```powershell
py -3.12 -m venv backend/.venv
.\backend\.venv\Scripts\python.exe -m pip install -r backend/requirements-dev.txt
npm.cmd --prefix frontend ci
```

### 2. 连接数据库并建表

准备一个已有的数据库，给连接账号授予创建 schema 的权限。已有本地连接配置时保留原文件，首次配置时复制模板。

```powershell
Copy-Item database/connection.example.json database/connection.local.json
```

在 `database/connection.local.json` 中填写主机、端口、数据库名、用户名和密码。新库执行以下命令创建 `conference` 模式、表和索引。已有该模式的项目可跳过建表。

```powershell
.\backend\.venv\Scripts\python.exe database/apply_schema.py --config database/connection.local.json
```

### 3. 配置发信邮箱

系统通过邮件发送初始密码和密码重置链接。已有本地 SMTP 配置时保留原文件，首次配置时复制模板。

```powershell
Copy-Item backend/config/smtp.example.json backend/config/smtp.local.json
```

使用 QQ 邮箱时，开启 SMTP 服务，在 `backend/config/smtp.local.json` 中将 `username` 和 `sender` 填为发件邮箱，`password` 填为 SMTP 授权码。模板默认使用 `smtp.qq.com` 的 465 端口。

### 4. 设置平台管理员

将示例邮箱替换为能接收邮件的管理员邮箱，执行一次即可。

```powershell
.\backend\.venv\Scripts\python.exe backend/scripts/init_platform_admin.py --email admin@example.com
```

新账号通过邮件获取初始密码，首次登录时修改密码。已有账号沿用原密码。完成后返回[快速启动](#快速启动)。

## 项目结构

| 目录 | 内容 |
| --- | --- |
| `frontend/src/` | Vue 3 页面、组件和 API 请求 |
| `backend/app/` | FastAPI 应用、业务模块和数据库访问 |
| `backend/scripts/` | 平台管理员初始化脚本 |
| `database/` | openGauss 建表、索引和连接模板 |
| `database/migrations/` | 已有数据库的历史升级脚本，新建数据库时跳过 |
| `tests/` | 单元测试、集成测试、数据库与性能验证 |
| `storage/uploads/` | 本地上传的论文、附件和图片 |

## 运行测试

单元测试可独立运行。

```powershell
.\backend\.venv\Scripts\python.exe -m pytest tests/unit -q
```

运行全套单元测试和集成测试前，设置数据库连接配置路径。数据库测试会创建临时模式，结束后自动清理。

```powershell
$env:TEST_DB_CONFIG = (Resolve-Path database/connection.local.json).Path
.\backend\.venv\Scripts\python.exe -m pytest -q
```

数据库专项验证和并发测试可分别执行。并发测试使用本机 18001 端口。

```powershell
.\backend\.venv\Scripts\python.exe tests/database/verify_schema.py --config database/connection.local.json
.\backend\.venv\Scripts\python.exe tests/performance/verify_load.py
```
