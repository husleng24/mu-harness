# Codex Goal 启动提示词 · R34–R41

使用 Codex CLI，在 `mu-environment` 工作树启动。若你现在位于同级的 `mu-harness` 主工作树，在终端执行下面三行。确认当前分支为 `refactor/environment-first`，且可以读取[目标文档](r34-r41-goal.md)。

```sh
cd ../mu-environment
git status --short --branch
codex
```

将下一段完整粘贴到 Codex CLI 的输入框。它会启动实施。实验规模和验收判据只在目标文档中维护。启动工程任务不会自动授予账户使用权和新一轮模型费用。

```text
/goal 在 mu-environment 工作树的 refactor/environment-first 分支实施并独立验收 docs/r34-r41-goal.md 全部八项。让用户从 Linux 和 macOS 的普通 CLI 或 TUI 发起一次受限编码任务，自动准备和回收环境，完成完整 μ 构建、独立核验和经单独批准的多文件补丁交付。用真实任务定位长程失败，只改一个因素，用保留题验证，再用同条件的 μ、Pi、Codex 实测量化差距。先核对工作树、AGENTS.md、docs/design.md、目标文档和已有的 docs/acceptance/r34-r41/progress.md。没有记录就从 R34 建立基线，有记录则核对证据、预算和未决效果后续做。不要停在规划、编译或单个里程碑。共享现有 Submission、Task、Host 和 Environment，保留逐项授权和用户变更。受限执行失败就停止相应操作，禁止退回宿主执行。只在专用一次性 Linux 客机内做特权测试。先完成无需额外授权的实现与验证。R33 额度已结束，付费、账户使用或对外发送材料前核对本轮明确授权，未授权先列明所需范围，同时继续独立工作。不创建远端工作流，不推送。每阶段保留可核对的命令、脱敏结果和本地提交，按第 6 节更新进度。八项有证据、双平台实测和全部预登记试次齐备、总检查通过后才能完成。负结果如实报告，缺测或条件不足不得计为通过。最后交付验收表、复现入口、成本、采纳决定和限制。
```

## 续做

- 同一 CLI 线程内用 `/goal` 查看目标和状态。若目标已暂停，补充缺少的条件后用 `/goal resume`。
- 新线程在同一工作树粘贴同一段目标。先读 `docs/acceptance/r34-r41/progress.md` 并核对真实产物。找不到该文件时确认是否已有未核销调用或用户变更，再决定从哪里继续。
- 缺少外部授权时，要求先汇报离线通过项、未完成项、预计请求与费用上限。批准时写明模型、数据范围、实验范围、请求和时间上限、总金额及停止条件。不要把密钥粘贴到对话里。

适用范围为交互式 Codex CLI。其他客户端的持续工作控件可能不同，见 [OpenAI 的 Goal 使用指南](https://developers.openai.com/cookbook/examples/codex/using_goals_in_codex)。
