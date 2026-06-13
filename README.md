# Codex Reset

Codex 额度管理 & 重置系统。Token 存浏览器本地，后端仅代理 API。

## 快速开始

```bash
pip install -r requirements.txt

# 必须设置
export ADMIN_PASSWORD="your_password"
export SECRET_KEY="$(openssl rand -hex 32)"

# 可选：自用模式（跳过 CDK，直接用）
export SELF_USE_MODE="true"

python app.py
```

- 用户页：http://127.0.0.1:5300
- 管理后台：http://127.0.0.1:5300/admin

## 自用模式

`SELF_USE_MODE=true` 时跳过 CDK 激活，隐藏 CDK UI，重置无需兑换码。适合个人部署。

## Docker 部署

```bash
# 编辑 docker-compose.yml 环境变量
docker-compose up -d
```

生产环境见 `docker-compose.prod.yml`，远程升级用 `upgrade.sh`。

## 环境变量

| 变量 | 默认值 | 说明 |
|------|--------|------|
| `ADMIN_USERNAME` | `admin` | 管理后台用户名 |
| `ADMIN_PASSWORD` | `change_me_in_production` | **必须修改** |
| `SECRET_KEY` | 自动生成 | Flask session 密钥 |
| `SELF_USE_MODE` | `true` | 自用模式（默认开启）|
| `CHATGPT_PROXY` | - | HTTPS 代理 |
| `DB_PATH` | `data/cdk_system.db` | 数据库路径 |
| `LOG_LEVEL` | `INFO` | 日志级别 |

## License

MIT
