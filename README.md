# 安徽交科 · 企业自用流水查询软件（NAS / Docker 版）

基于 **Flask + SQLite** 的企业自用财务台账软件，以 Docker 容器方式运行在飞牛 fnOS / Linux 服务器 / 任意支持 Docker 的主机上，浏览器访问。支持一家或多家公司、每家公司多个银行账户分别建账。数据只保存在自己的 `data/finance.db` 单文件里，不联网、不上传。

镜像由 GitHub Actions 自动构建并发布：

- `ghcr.io/colin9959/ahjk-finance:latest`（最新版）
- `ghcr.io/colin9959/ahjk-finance:<版本号>`（如 `1.2.7`，对应每次发布）

## 功能模块

| 序号 | 模块 | 说明 |
| --- | --- | --- |
| 01 | 流水表 | 多公司、多银行账户流水台账，按交易方查询、余额自动重算、流水表导入（两遍确认删除、冲突可覆盖/跳过） |
| 02 | 报销登记 | 逐笔登记与 Excel 导入、按项目编码筛选、按项目汇总报销费用、批量删除 |
| 03 | 项目编码库 | 同一账户下所有公司共用一份项目编码库，支持导入/新增/编辑/删除，编码全库唯一 |
| 04 | 发票查询统计 | 销售发票 / 进项成本发票；支持电子发票 PDF 识别、税务局导出 Excel、原有发票台账 Excel 导入；销售发票关联项目编码与合同 |
| 05 | 供应商库 | 进项发票口径的供应商欠款、名称自动匹配流水、手动查流水关联、无发票交易方 |
| 06 | 项目回款统计 | 按购买方名称自动匹配收入流水、手动查流水关联（支持跨公司账户并显著标明）、手动录入回款、可拆分收款 |
| 07 | 保证金查询 | 保证金明细与退回记录自动/手动匹配 |
| 08 | 汇总查询统计 | 费用收支按公司/账户汇总、可勾选多公司合计，每家公司下各银行账户分别成列 |
| 09 | 费用类型管理 | 自定义收入/支出/资金往来类型 |
| 10 | 登录与备份 | 管理员账号登录、自动备份（自定义周期、保留份数）与 WebDAV 远程备份 |

各模块均支持按时间区间导出 Excel（流水表导出格式与原始台账一致）。

## 快速部署

### 1. 准备目录

```bash
mkdir -p /vol1/1000/docker/ahjk-finance/data
cd /vol1/1000/docker/ahjk-finance
# 下载本仓库的 docker-compose.yml（也可直接 git clone 整个仓库，或只用 docker run）
curl -fsSL -o docker-compose.yml https://raw.githubusercontent.com/colin9959/ahjk-finance/main/docker-compose.yml
```

### 2. 启动

```bash
sudo docker compose pull
sudo docker compose up -d
```

首次启动自动在 `data/` 下建空库，打开 `http://<主机IP>:8765`，首次访问设置管理员密码（管理员用户名固定为 `安徽交科`）。

也可以不用 compose：

```bash
sudo docker run -d --name ahjk-finance --restart unless-stopped \
  -p 8765:8765 \
  -e TZ=Asia/Shanghai -e FINANCE_HOST=0.0.0.0 -e FINANCE_PORT=8765 -e FINANCE_NO_BROWSER=1 \
  -e FINANCE_DB=/data/finance.db -e FINANCE_THREADS=8 -e FINANCE_TRUST_PROXY=1 \
  -v /vol1/1000/docker/ahjk-finance/data:/data \
  ghcr.io/colin9959/ahjk-finance:latest
```

### 3. 升级

只需重新拉取镜像并重建容器，账本数据在 `data/` 里不受影响：

```bash
sudo docker compose pull
sudo docker compose up -d
```

想锁定版本可把 `docker-compose.yml` 里的 `latest` 改成版本号 tag（如 `1.2.7`）。

### 自行构建（可选）

```bash
sudo docker build -t ahjk-finance:local .
```

## 数据与备份

- 唯一数据文件：`data/finance.db`（SQLite，WAL 模式下同目录会有 `finance.db-wal` / `finance.db-shm`）。
- **本仓库不包含任何业务数据**：`.gitignore` 已排除 `data/`、`*.db`、`backup/` 等；请勿把账本库、发票、流水或其他真实数据提交到公开仓库。
- 软件内「自动备份」（右上角账号菜单）支持自定义周期与保留份数，并可上传到自己的 WebDAV；备份保存在 `data/backup/`。
- 也可用 `nas/backup.sh`（SQLite 备份 API）在线备份：`sudo sh nas/backup.sh`。
- 恢复：停容器 → 备份文件放回 `data/finance.db` → 删除旧 `-wal` / `-shm` → 启动。

## 环境变量

| 变量 | 默认 | 说明 |
| --- | --- | --- |
| `FINANCE_HOST` | `127.0.0.1`（容器内 `0.0.0.0`） | 监听地址 |
| `FINANCE_PORT` | `8765` | 监听端口 |
| `FINANCE_DB` | `/data/finance.db`（容器） | 数据库文件路径 |
| `FINANCE_NO_BROWSER` | 未设置 | 设为 `1` 时不自动打开浏览器（容器内固定） |
| `FINANCE_THREADS` | `8` | waitress 工作线程数 |
| `FINANCE_TRUST_PROXY` | 未设置 | 设为 `1` 时信任反向代理头（lucky 等 https 反代） |

## 使用说明

- 完整功能说明：[`使用说明.md`](使用说明.md)
- 飞牛 NAS 部署与排错：[`nas/部署说明.md`](nas/部署说明.md)

## 安全提示

- 不要把 8765 端口直接映射到公网；外网访问请走反向代理 + https。
- 管理员密码以加盐哈希保存在数据库中，不存明文；忘记密码可在部署目录执行 `sudo docker compose exec finance python app.py --reset-password` 重置（不影响业务数据）。
- 登录状态 Cookie 默认保持 30 天。
