# 私有部署

脉络以单个 Docker Compose 服务运行。容器以普通用户运行，SQLite 数据写入独立的 `store` 卷。生产环境只启动一个实例，并通过同一域名访问页面与 API。

## 首次启动

需要 Docker Engine 和 Compose v2。复制配置模板，在 `.env` 填写管理员账号。

```bash
cp .env.example .env
chmod 600 .env
```

下列命令将随机主密钥写入配置文件的空白项。每个实例使用独立主密钥。主密钥与备份文件分开存放。

```bash
python3 - <<'PY'
import base64
import secrets
from pathlib import Path

path = Path(".env")
lines = path.read_text(encoding="utf-8").splitlines()
if "APP_SECRET_KEY=" not in lines:
    raise SystemExit("请检查配置文件中的空白主密钥项")
key = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode("ascii")
lines[lines.index("APP_SECRET_KEY=")] += key
path.write_text("\n".join(lines) + "\n", encoding="utf-8")
PY
docker compose build app
docker compose run --rm app /app/.venv/bin/python -m backend.bootstrap
docker compose up -d --wait
curl -fsS http://127.0.0.1:8000/api/health
```

引导容器通过标准输入读取至少 12 字符的管理员密码，交互输入关闭回显。引导完成后容器自动移除。持续运行的应用从数据库读取 Argon2id 管理员哈希。

浏览器访问 `http://127.0.0.1:8000`。设置中依次配置模型接口、维基百科代理与抽取指令。模型连通性测试会发出一次最小请求，使用绑定到当前模型地址的密钥。启用的代理只用于维基百科。更换模型或代理地址后，可重新输入或清除绑定到旧地址的凭据。

通过 API 单独新增或更换凭据时，在 `expected_addresses` 中提交编辑时看到的 `llm_base_url` 或 `proxy_url`。同时更换地址和凭据时，可在同一次请求中提交新地址，并在 `expected_addresses` 中提交旧地址用于检查并发修改。冲突返回 `409`，刷新后重新填写。

## 服务器访问

Compose 仅在本机回环地址发布端口。通过同机反向代理提供 HTTPS，保留请求 Host，把请求转发至应用端口。在 `APP_PUBLIC_ORIGIN` 填写浏览器实际访问的完整 HTTPS 源，例如 `https://relationship.example.com`，更新后重新创建应用容器。浏览器通过该源发送写请求和会话 Cookie。反向代理的上传上限至少设为 257 MiB，才能从界面恢复 256 MiB 的备份。

## 备份和恢复

1. 在「备份与恢复」下载 SQLite 快照。文件包含库内私有资料、管理员密码哈希及加密后的模型和代理设置。
2. 在目标实例配置与快照一致的主密钥。选择文件并点击「校验备份」。应用会检查 SQLite 完整性、外键、迁移记录、结构及加密设置。
3. 点击「恢复数据库」，再确认覆盖。恢复会替换整个库和管理员密码，并撤销所有会话。重新使用备份时的管理员账号和密码登录。

导入、导出单文件上限为 256 MiB。升级前先导出快照。保留数据卷，重建容器后从同一卷继续启动。迁移 SQL 按版本顺序执行，已应用的文件不可改写。

## 本地验证和 CI

需要 Python 3.12+、uv 和 Node.js 24。Windows 使用 Git Bash 执行 Bash 脚本。

```bash
uv sync --locked
npm ci --prefix frontend
bash scripts/check.sh static
bash scripts/check.sh unit
APP_E2E_REQUIRED=1 bash scripts/check.sh full
```

`static` 运行 Ruff、Pyright 与 TypeScript，`unit` 运行 pytest 契约/单测和 Vitest，`full` 依次运行两项检查、生产构建和浏览器用例。先执行 `npx --prefix frontend playwright install chromium` 安装测试浏览器，或设置 `APP_CHROME_EXECUTABLE` 指向正式 Chrome。浏览器未配置时，普通 `full` 明确输出跳过。设置 `APP_E2E_REQUIRED=1` 后，浏览器缺失会失败。已有独立 Python 环境可用 `CHECK_PYTHON` 指定解释器。

`uv run --locked python tests/deployment_smoke.py` 以合成凭据创建隔离的 Compose 项目，检查一次性首启、鉴权与重建容器后的数据持久化。

代码推送和 PR 自动执行 `fast`。准备合入时由维护者为待合入 PR 加 `run-slow` 标签，核对当前候选提交上的 `slow` 已通过。纯文档与治理变更走现有治理工作流。
