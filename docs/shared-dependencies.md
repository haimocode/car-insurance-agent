# 跨设备共享开发依赖

## 架构

当前 Windows 设备作为唯一依赖主机，运行 Redis、Milvus、MinIO、etcd、OpenTelemetry、Prometheus 和 Grafana。第二台开发设备通过 Tailscale 加密私网访问 Redis、Milvus 和 OTLP，不运行自己的数据库容器。

该方案不要求两台设备处于同一局域网，只要求两台设备能联网并加入同一个 tailnet。不要在路由器上为这些端口配置公网转发。

## 暴露范围

| 服务 | 端口 | 访问范围 |
| --- | --- | --- |
| Redis | `6379` | Tailscale 私网，启用密码 |
| Milvus | `19530` | Tailscale 私网，由 tailnet ACL 控制 |
| OTLP gRPC/HTTP | `4317`、`4318` | Tailscale 私网 |
| etcd、MinIO | 内部端口 | 不对远程设备开放 |
| Attu、Prometheus、Grafana | 本机端口 | 默认只绑定 `127.0.0.1` |

Milvus 当前 demo 未启用应用层账号认证，因此必须保持 Tailscale 私网绑定，并在 Tailscale ACL 中只允许第二台开发设备访问 `19530`。

## 首次配置

1. 在两台设备安装 Tailscale，并登录同一个账号或 tailnet。
2. 在依赖主机启用 Tailscale 的 Run Unattended，保证注销用户后私网仍在线。
3. 在依赖主机运行：

```powershell
powershell -ExecutionPolicy Bypass -File scripts\initialize-shared-dependencies.ps1
powershell -ExecutionPolicy Bypass -File scripts\start-shared-dependencies.ps1
```

初始化脚本读取本机 Tailscale IPv4，生成不会提交到 Git 的 `.env.infrastructure` 和随机密码。Docker 容器使用 `restart: unless-stopped`，Docker Desktop 仍需设置为随 Windows 登录启动。

## 第二台设备

初始化脚本会生成使用稳定 Tailscale `100.x` 地址的 `.env.remote`，可安全传递到第二台设备。文件同时记录可选 MagicDNS 名称；只有两台设备都启用 MagicDNS 时才切换使用该名称。Redis 密码不要通过 Git 提交。

第二台设备不要运行 `docker compose up`，也不要在两台设备同时执行 `services/rag/ingest.py --write`。知识入库保持单一写入者，两个 Agent 实例可同时读取 Milvus 和使用 Redis。

## 验证

在第二台设备执行：

```powershell
Test-NetConnection <tailscale-hostname> -Port 19530
Test-NetConnection <tailscale-hostname> -Port 6379
python services/rag/search.py "交强险调高" --milvus-host <tailscale-hostname>
```

确认公网 IP 无法直接连接这些端口，并确认 Attu、Prometheus 和 Grafana 仍只能从依赖主机访问。

## 数据一致性与备份

- Redis 使用 AOF，Milvus、etcd 和 MinIO 数据保存在依赖主机的 `data/`。
- 共享依赖主机是单点故障；关机、休眠、Docker Desktop 未启动时，第二台设备无法开发。
- 定期停写后备份整个 `data/` 目录和 `.env.infrastructure`。凭据备份应加密保存，不能提交 Git。
- 恢复时先停止 Compose，恢复同一份数据目录和凭据，再启动服务，避免复制运行中的数据库文件。

## 回滚

运行 `scripts\stop-shared-dependencies.ps1` 停止共享栈。将 `SHARED_HOST_BIND` 改为 `127.0.0.1` 后重新启动，可立即恢复为仅本机访问模式；已有数据目录不会被删除。
