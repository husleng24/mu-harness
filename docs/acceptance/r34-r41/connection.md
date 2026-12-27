# 一次性合成连接测试

## 范围

用户只批准在现有公开临时分支上另做一次固定合成报文的连接测试。仅由一次性托管 runner 运行临时端点，Mac 只向外连接。没有模型调用、题面、客户端记录、账本、用户凭据或私有材料。没有开放任意消息、命令、文件或转发接口。没有改动 main。

[临时工作流](https://github.com/husleng24/mu-harness/blob/5fc5b22002f20028195bdd1eba25072d8429cc25/.github/workflows/deep-swe.yml)只选本次合成测试。固定 [cloudflared 2026.12.2](https://github.com/cloudflare/cloudflared/releases/tag/2026.12.2) 的 Linux amd64 下载摘要，使用 [Quick Tunnel](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/)。临时网址公开可达，服务可见连接元数据。为避免依赖网址保密，[固定对端](../../../benchmarks/clients/channel_fixture.py)使用标准库 TLS 1.3 双向认证，双方预先核对对方的短期公开证书。外层 HTTPS 另查受信根。原始认证私钥不离开生成端。

Mac 端的公有证书指纹随此次提交固定。Mac 端只读取与操作者、分支、提交和首次运行完全匹配的就绪归档。先核对归档 ID、摘要和唯一 JSON，再接收临时网址和 runner 的公有证书。固定报文包含当前运行号。只有双方在完成三个往返及 TLS 关闭后，均记录相同的有序帧摘要和身份，才算通过。公开记录不保留具体网址和证书文本。

## 实测

[作业 160978599697](https://github.com/husleng24/mu-harness/actions/runs/52062518454/job/160978599697)与[脱敏记录](evidence/connection-01.json)。SSH 默认连接超时，GitHub CLI 的 OAuth 权限不含工作流修改，未改令牌权限。使用 GitHub [官方 SSH 入口](https://docs.github.com/en/authentication/troubleshooting-ssh/using-ssh-over-the-https-port)及原有 Git 身份推送原提交，仅触发一次作业。

- 托管 runner 成功启动并发布就绪归档。Mac 在作业运行中完成身份、摘要和临时端点检查。当地 Python 3.12 的默认信任库为空，显式选择 `/etc/ssl/cert.pem` 后加载 123 个 CA，未关闭证书核对。
- Mac 的固定测试命令约 23.8 秒后报告 `TimeoutError`。当时没有分段计数，无法确定等待发生在建立外层连接、等待响应还是传输过程，不能归因于某一网络或服务。双方均无完整回执，不得视为已联通。未重发报文。
- 请求取消后确认作业为 `cancelled`，清理步骤为 `success`，发布完成回执的步骤跳过。Mac 端已删除一次性测试私钥。不能把取消清理等同于 TLS 正常关闭。该作业没有正式试次授权。

## 离线复查

```sh
python3 -B -m unittest discover -s benchmarks/clients -p 'test_channel*.py'
python3 -IB benchmarks/clients/check_joint.py
python3 -B benchmarks/verify_goal.py docs/acceptance/r34-r41
```

第一次命令通过 9 项，包含错误身份、错误运行号、密文变更、关闭过程、固定报文和拒绝未经核对的网址。六组本地检查 31、235、123、12、15、3 共 419 项。只能证明本地内存行为。已结束的临时端点不可复用。

实际启动使用 `channel_test.py identity`、受信工作流中的 `server`、就绪归档验证后的 `client`，完整参数见[入口](../../../benchmarks/clients/channel_test.py)。在线复验需新的临时身份和适用的授权。
