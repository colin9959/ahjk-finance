# 安徽交科 · 企业自用办公系统（NAS / Docker 版）

基于 **Flask + SQLite** 的企业自用财务 / 办公台账软件，以 Docker 容器方式运行在飞牛 fnOS / Linux 服务器 / 任意支持 Docker 的主机上，浏览器访问。按 **财务部 / 业务部 / 综合部** 三个部门组织功能，支持一家或多家公司、每家公司多个银行账户分别建账。数据只保存在自己的 `data/finance.db` 单文件里，不联网、不上传。

镜像由 GitHub Actions 自动构建并发布：

- `ghcr.io/colin9959/ahjk-finance:latest`（最新版）
- `ghcr.io/colin9959/ahjk-finance:<版本号>`（如 `1.3.2`，对应每次发布）

每个版本的更新内容见 [Releases](https://github.com/colin9959/ahjk-finance/releases) 与 [`CHANGELOG.md`](CHANGELOG.md)。

## 功能模块

### 首页概览

登录后默认进入首页，展示三个部门卡片与部门概览：

- **财务部**：账户余额合计、保证金待退还金额
- **业务部**：不显示概览，仅列模块入口
- **综合部**：证书总数、6 个月内到期预警数、3 个月内临期 / 已过期数，并列出临期证书

### 财务部（01–08）

| 序号 | 模块 | 说明 |
| --- | --- | --- |
| 01 | 流水表 | 多公司、多银行账户流水台账，按交易方查询、余额自动重算、流水表导入（两遍确认删除、冲突可覆盖/跳过） |
| 02 | 报销登记 | 逐笔登记与 Excel 导入、按项目编码筛选、按项目汇总报销费用、批量删除 |
| 03 | 项目编码库 | 同一账户下所有公司共用一份项目编码库，支持导入/新增/编辑/删除，编码全库唯一；按「`AHJK` 开头优先，其后字母前缀 A→B→C、年份、尾数」排序；所有选择项目编码的下拉框均支持编码/名称模糊搜索 |
| 04 | 发票查询统计 | 销售发票 / 进项成本发票；支持电子发票 PDF 识别、税务局导出 Excel、原有发票台账 Excel 导入；销售发票关联项目编码与合同 |
| 05 | 供应商库 | 进项发票口径的供应商欠款、名称自动匹配流水、手动查流水关联、无发票交易方 |
| 06 | 项目回款统计 | 按购买方名称自动匹配收入流水、手动查流水关联（支持跨公司账户并显著标明）、手动录入回款、可拆分收款 |
| 07 | 保证金查询 | 保证金明细与退回记录自动/手动匹配 |
| 08 | 汇总查询统计 | 费用收支按公司/账户汇总、可勾选多公司合计，每家公司下各银行账户分别成列 |

### 业务部（09）

| 序号 | 模块 | 说明 |
| --- | --- | --- |
| 09 | 合作项目结算 | 项目名称/编码取自项目编码库，其余数据独立保存：开票信息、回款信息、成本发票明细、支付明细、收费情况明细。开票/成本发票支持发票 PDF 识别或手动录入（成本票不做购销方向过滤，不写入财务部发票查询统计）；按项目编号查询、按现有结算表格式导出 Excel。自动计算进项税差额、成本票差额、各单位发票剩余金额与库存金额（库存金额首笔 = 回款金额 − 本次支付，之后 = 上次库存金额 − 本次支付） |

### 综合部（10–11）

| 序号 | 模块 | 说明 |
| --- | --- | --- |
| 10 | 仓管台账 | 参数表、入库记录、出库记录、库存统计 4 个小模块；支持现有仓库台账 Excel 导入（覆盖/合并），项目编码取自项目编码库，出库记录按项目编码查询与导出，全部支持批量删除 |
| 11 | 证书统计 | 公司证书、人员证书两部分；同一人员多本证书合并在同一序号，默认折叠只显示第一本证书（点姓名旁「N 本」展开其余、再点「收起」折叠）；新增人员证书可在弹窗左下角“增加证书”一次录入多本；记录有效期（支持“长期有效”），到期前 6 个月开始预警，剩余 3 个月及以内每次进入证书统计栏目弹窗提醒（仓管台账不弹窗）；支持导出 Excel |

### 系统管理

| 模块 | 说明 |
| --- | --- |
| 用户设置 | 管理员专属。管理员用户名与密码在首次进入系统时自定义（留空默认 `安徽交科`）；管理员可新增 / 编辑 / 删除普通用户，按模块勾选其可访问的部门与模块，权限同时作用于菜单显示与后端接口 |
| 费用类型管理 | 管理员专属，自定义收入/支出/资金往来类型 |
| 自动备份 | 自定义周期、保留份数，并支持上传到自己的 WebDAV |

所有模块均支持按时间区间导出 Excel（流水表、合作项目结算表、仓管台账、证书统计均按对应格式导出）。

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

首次启动自动在 `data/` 下建空库，打开 `http://<主机IP>:8765`，首次访问进入「初始化管理员」页面：管理员用户名可自定义（留空默认 `安徽交科`），并设置登录密码；已有账本（含从旧版本升级的）沿用原管理员账号密码，直接登录即可。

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

想锁定版本可把 `docker-compose.yml` 里的 `latest` 改成版本号 tag（如 `1.3.2`）。

## 版本更新记录

每次发布的更新说明都会同时写入 GitHub Releases 与 [`CHANGELOG.md`](CHANGELOG.md)。当前版本 **v1.3.2** 的更新要点：

1. 证书统计 · 人员证书：同一人多本证书默认折叠只显示第一本证书，点姓名旁「N 本 ▾」展开其余、点「收起 ▴」折叠。
2. 登录页：删除底部「数据保存在 data/finance.db」提示。
3. 项目编码：编码表按 `AHJK` 开头优先、其后字母前缀（A→B→C）、年份、尾数排序；所有选择项目编码的下拉框支持输入编码或名称模糊搜索。
4. 合作项目结算 · 支付明细「库存金额」：首笔 = 回款金额 − 本次支付，之后 = 上次库存金额 − 本次支付。
5. 发布流程每次更新自动生成 GitHub Release 更新说明。

更早版本（v1.3.1 / v1.3.0 / v1.2.8 / v1.2.7）的更新内容见 [`CHANGELOG.md`](CHANGELOG.md) 与 Releases 页面。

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
- 版本更新记录：[`CHANGELOG.md`](CHANGELOG.md)（各版本详细更新内容）、[Releases](https://github.com/colin9959/ahjk-finance/releases)
- 飞牛 NAS 部署与排错：[`nas/部署说明.md`](nas/部署说明.md)

## 安全提示

- 不要把 8765 端口直接映射到公网；外网访问请走反向代理 + https。
- 管理员与普通用户的密码均以加盐哈希保存在数据库中，不存明文；忘记密码可在部署目录执行 `sudo docker compose exec finance python app.py --reset-password` 重置（会清空所有账号含普通用户，之后重新初始化管理员，不影响业务数据）。
- 登录状态 Cookie 默认保持 30 天。
