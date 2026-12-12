# 2026-12-13 单台 DGX Spark 上的 Qwen4-35B-A3B 复测

**保留 FastQ-RHT16 和自适应 DFlash2 的原生产配置。** 本轮测试 10 组候选，另测三次原版。原版固定窗口为 139.99–144.97 token/s。加 n-gram 31 后初筛 142.92、复测 147.30，复测略快，但中文首正文晚了 1.14 秒，四路混合也下降。自适应 MTP 加 n-gram 31 在中文长文、代码和四路混合方面表现较好，完整回答则要等待更久。繁体中文草稿在简体中文任务中缩短了首正文等待时间，但完整回答单发速度下降。没有一组在单发、中文和实际等待时间上展现出稳定的综合优势。

本次以单请求解码为主，另外记录中文正文等待时间、完整回答耗时和四路混合吞吐。[原生产版本](https://github.com/keplerzip/dgx-qwen4-35b-a3b/commit/7de7349a67272df6406e4c233a94f948408fb466)在试验前已存档。表内每个配置名都链接到相应的 JSONL。[各任务汇总](performance.json)包含引擎计时、草稿接受率和各阶段的样本数。

## 完整复测

速度单位为 token/s。固定窗口是数学、Python、中文长文、英文叙事四个任务各取前 512 个输出 token。六类回答是中文通知、解释、计划、Python、算术、英文短信，每题正反顺序各跑一次，输出上限 8,192，允许自然结束。“中文”只统计这三项中文写作。“首正文”是请求发出到第一个非空正文增量的中位秒数。总量和总耗时只算这 12 个完整回答。

| 配置 | 固定窗口 | 六类回答 | 中文 | 中文首正文 s | 总输出 token | 总耗时 s | 四路混合 |
|---|---:|---:|---:|---:|---:|---:|---:|
| [原版，切换前](dec13-baseline.jsonl) | 139.99 | 186.16 | 182.12 | 6.54 | 9,830 | 53.84 | 200.99 |
| [原版，重启后](dec13-restored.jsonl) | 144.97 | 197.59 | 195.35 | 6.24 | 12,258 | 62.40 | 205.01 |
| [原版，再次运行](dec13-repeat.jsonl) | 143.70 | 194.43 | 200.57 | 6.36 | 11,991 | 61.51 | 203.09 |
| [DFlash2 成本 0.10](sweep-final-kernel-wide.jsonl) | 141.27 | 209.88 | 200.56 | 8.00 | 14,257 | 71.25 | 204.50 |
| [DFlash2 + n-gram 31](confirm-kernel-copy.jsonl) | 147.30 | 201.89 | 185.33 | 7.38 | 12,040 | 63.67 | 200.73 |
| [MTP + n-gram 31](confirm-mtp-copy.jsonl) | 146.09 | 191.55 | 186.82 | 9.13 | 14,581 | 78.40 | 218.43 |
| [原版 + DFlash2 TC-v1](confirm-tc.jsonl) | 143.90 | 185.55 | 181.12 | 5.64 | 10,631 | 58.37 | 199.32 |

相同输入与温度下，重复运行仍会产生不同推理长度和正文。自适应 DFlash2 成本调到 0.10 后，完整回答的解码速度达到 209.88 token/s，而 12 次合计输出比重启后的原版多 1,999 token，耗时增加 8.85 秒。该配置的固定窗口下降约 2.6%，中文首正文晚约 1.76 秒。用单次高值替代完整表会掩盖这部分等待。

最后的中文草稿 TC-v1 以相同的六类完整请求复测。相比重启后原版，中文首正文由 6.24 秒提前至 5.64 秒，但这 12 个回答共少生成 1,627 个 token，三项中文写作解码速度从 195.35 降至 181.12 token/s。固定窗口的草稿接受率也从 59.1% 降至 58.0%。这组结果不足以说明当前简体中文负载有持续的解码提速。

## 分任务结果

固定窗口测的是每个提示的开头 512 个 token，包括推理。多轮测试时，每个单元格是同一任务的中位数。

| 配置 | 数学证明 | Python | 中文长文 | 英文叙事 |
|---|---:|---:|---:|---:|
| [原版，切换前](dec13-baseline.jsonl) | 204.35 | 132.50 | 125.40 | 113.10 |
| [原版，重启后](dec13-restored.jsonl) | 212.39 | 137.02 | 132.52 | 114.53 |
| [原版，再次运行](dec13-repeat.jsonl) | 208.48 | 132.51 | 129.67 | 119.04 |
| [DFlash2 成本 0.10](sweep-final-kernel-wide.jsonl) | 206.24 | 138.16 | 122.45 | 114.14 |
| [DFlash2 + n-gram 31](confirm-kernel-copy.jsonl) | 200.66 | 145.72 | 132.19 | 121.79 |
| [MTP + n-gram 31](confirm-mtp-copy.jsonl) | 182.15 | 152.08 | 140.97 | 116.63 |
| [原版 + DFlash2 TC-v1](confirm-tc.jsonl) | 204.80 | 135.37 | 131.30 | 117.80 |

完整回答的各任务分别计时。短算术题对解码速度的几何平均与长篇计划有相同权重。比如 DFlash2 加 n-gram 31 在算术上达到 279.50 token/s，三项中文写作却只有 185.33 token/s。为评估这一项的影响，额外去掉算术后计算其余五项，原版重启后为 198.33，DFlash2 加 n-gram 31 为 189.18。主表保留全部六项。

| 配置 | 中文通知 | 中文解释 | 中文计划 | Python | 算术 | 英文短信 |
|---|---:|---:|---:|---:|---:|---:|
| [原版，切换前](dec13-baseline.jsonl) | 176.06 | 183.54 | 186.94 | 208.05 | 191.87 | 172.62 |
| [原版，重启后](dec13-restored.jsonl) | 191.34 | 193.54 | 201.30 | 188.83 | 193.88 | 218.02 |
| [原版，再次运行](dec13-repeat.jsonl) | 201.37 | 189.62 | 211.31 | 186.13 | 197.21 | 182.38 |
| [DFlash2 成本 0.10](sweep-final-kernel-wide.jsonl) | 197.88 | 180.10 | 226.38 | 209.02 | 262.12 | 193.36 |
| [DFlash2 + n-gram 31](confirm-kernel-copy.jsonl) | 190.41 | 199.12 | 167.89 | 191.57 | 279.50 | 198.70 |
| [MTP + n-gram 31](confirm-mtp-copy.jsonl) | 189.89 | 179.40 | 191.40 | 156.01 | 251.19 | 193.30 |
| [原版 + DFlash2 TC-v1](confirm-tc.jsonl) | 196.68 | 174.91 | 172.72 | 191.23 | 172.52 | 208.18 |

## 引擎计时与长输入

引擎列采用 Infernix 返回的 `timings.predicted_per_second`。接受率是本阶段的 `sum(draft_n_accepted) / sum(draft_n)`。各算法草稿长度不同，接受率只能结合速度看。长输入是约 20.5K token 的独立合成台账，连续问两次，检查能否找回开头的编号。首次命中状态取决于此前是否执行过同一测试，详见各行的 `cached_input_tokens`。这里的长输入测试不代表接近 1M 时的吞吐。

| 配置 | 窗口引擎速度 | 完整引擎速度 | 窗口接受率 | 完整接受率 | 自然结束 | 长输入解码 |
|---|---:|---:|---:|---:|---:|---:|
| [原版，切换前](dec13-baseline.jsonl) | 139.73 | 185.64 | 57.8% | 73.8% | 12/12 | 157.24 |
| [原版，重启后](dec13-restored.jsonl) | 144.70 | 196.95 | 59.1% | 75.9% | 12/12 | 165.58 |
| [原版，再次运行](dec13-repeat.jsonl) | 143.42 | 194.06 | 59.0% | 75.3% | 12/12 | 171.15 |
| [DFlash2 成本 0.10](sweep-final-kernel-wide.jsonl) | 140.99 | 208.64 | 53.5% | 71.1% | 12/12 | 169.43 |
| [DFlash2 + n-gram 31](confirm-kernel-copy.jsonl) | 147.01 | 200.91 | 58.7% | 72.3% | 12/12 | 168.08 |
| [MTP + n-gram 31](confirm-mtp-copy.jsonl) | 145.81 | 190.91 | 70.2% | 79.5% | 12/12 | 172.39 |
| [原版 + DFlash2 TC-v1](confirm-tc.jsonl) | 143.63 | 185.05 | 58.0% | 72.8% | 12/12 | 162.64 |

## 首批九组初筛

首批每组一次固定窗口、一次四路混合、三个中文短回答，每题各一次。按固定窗口和中文短回答两项速度的几何平均选出自适应成本 0.10，再复测固定窗口表现突出的 MTP 与中文首正文较早的 DFlash2 + n-gram。样本少，排名只用来选择下一轮测试对象。第十组 TC-v1 直接做完整复测。统计共 317 个非预热请求，包含固定窗口单发 96 个、四路合计 96 个、完整短回答 111 个和长输入 14 个。

| 配置 | 固定窗口 | 中文长文前 512 | 三项中文短回答 | 中文首正文 s | 四路混合 |
|---|---:|---:|---:|---:|---:|
| [sojufx SGLang fastest](sweep-soju.jsonl) | 98.03 | 88.47 | 70.35 | 14.17 | 157.55 |
| [Basalt Wave 21 适配版](sweep-basalt.jsonl) | 114.98 | 97.08 | 152.82 | 7.21 | 153.51 |
| [FastQ + DFlash2 默认](sweep-kernel.jsonl) | 141.83 | 119.10 | 181.15 | 5.96 | 203.80 |
| [FastQ + MTP + n-gram 31](sweep-mtp-copy.jsonl) | 144.94 | 139.39 | 175.75 | 9.15 | 219.69 |
| [FastQ + DFlash2 + n-gram 31](sweep-kernel-copy.jsonl) | 142.92 | 129.78 | 189.01 | 5.60 | 198.06 |
| [FastQ + DFlash2 成本 0.10](sweep-kernel-wide.jsonl) | 141.16 | 122.50 | 196.31 | 9.66 | 207.03 |
| [FastQ + DFlash2 成本 0.23](sweep-kernel-short.jsonl) | 139.56 | 130.72 | 167.51 | 6.67 | 213.88 |
| [RHT16-All + DFlash2](sweep-rht.jsonl) | 138.89 | 120.78 | 191.24 | 6.75 | 194.83 |
| [RHT16-All + MTP + n-gram 31](sweep-rht-mtp.jsonl) | 134.84 | 128.45 | 169.81 | 5.36 | 218.15 |

## 公网回归

恢复原版后，用 HTTPS 经过 NGINX、New API 和中继复测。Chat Completions、Responses、Messages 的 JSON 和流式请求均返回正确结果。末轮六组首次请求的缓存命中均为 0，重复请求命中 16,849–16,855 token。另用三个函数工具、长填充记录、`xhigh` 和 8,192 token 上限测试 Responses。推理产生 623 个增量，推理结束约 112 毫秒后开始输出正文。正文 62 个增量持续 1.37 秒，收到 `response.completed`。这些检查单列在[脱敏网关记录](gateway.json)，不计入本机速度。1M 上限和 15 张 4K 图片沿用[原版的验证](https://github.com/keplerzip/dgx-qwen4-35b-a3b/tree/7de7349a67272df6406e4c233a94f948408fb466/benchmarks/gb10-adaptive)，本轮未对所有候选跑满这两项。

## 引擎与适配

- 原版为 [Infernix GB10 8949734](https://github.com/eugene-kamenev/Infernix-dgx-spark-gb10/commit/89497340add53dce3b7a9300bfdbf5a8f3453efb)，FastQ-RHT16，自适应 DFlash2，额外的 n-gram 草稿关闭。新 Infernix 使用 [Eugene Kamenev 的 4d30f62](https://github.com/eugene-kamenev/Infernix-dgx-spark-gb10/commit/4d30f625df7389bafe02d95f844b145b9c379a1c)，源码归档 SHA-256 为 `7a437e6ac1c05cd51667fb7e9635a49f9b780ddeeee3087a81089c8cfd3433c3`。两版均应用同一套四个服务补丁。所有 FastQ 对照共用同一主模型、PLE 和模板。RHT16-All 两组按[上游新配方](https://github.com/eugene-kamenev/Infernix-dgx-spark-gb10/blob/4d30f625df7389bafe02d95f844b145b9c379a1c/docs/gb10/20261210-changelog.md)重新转换主模型。
- Infernix 均使用 `--draft-tokens auto`、`--kv-dtype nvfp4`、`--kv-capacity 3000000`、`--max-context 1048576`、`--max-concurrency 4`、`--host-context-mib 21504`。带 n-gram 的行使用 `--ngram-draft-tokens 31 --ngram-min-match 8`。DFlash2 的[代价参数](https://github.com/eugene-kamenev/Infernix-dgx-spark-gb10/blob/4d30f625df7389bafe02d95f844b145b9c379a1c/src/models/qwen4_exp/program/program_impl.h#L9364)是环境变量 `INFERNIX_DFLASH_DRAFT_COST`，默认 0.15，另测 0.10 和 0.23。独立的 `INFERNIX_DRAFT_EXPERT_PRUNE` 保持原有 0.10。候选实例不写 SSD 前缀快照。原服务保留 360 分钟间隔及空闲 60 秒再保存的策略。
- [sojufx 的 SGLang fastest](https://github.com/sojufx/Qwen4-35B-A3B-NVFP4-DGX-Spark-Recipe/tree/2b4040ac2a0350c902c62c04aca0ff794a99e11d)集成了 [Alssndr0](https://github.com/Alssndr0/qwen4-35b-a3b-spark) 的高频词表和验证优化。实测基于 ARM64 SGLang `0.5.24.dev1+gcd1dc28`，MXFP8 dense、输出头与草稿 gate/up，49,152 高频词，阈值 0.11，DFlash2 block 8。为支持本机的 1M 和 300 万 token 池，使用 FP8 KV。作者的 259.1 token/s 来自关闭推理的 400 token 代码样例，普通英文为 119.6 token/s，服务上下文 262K。
- [Bonelli Systems 的 Wave 21](https://github.com/bonellisystems/Qwen4-35B-A3B-1x-DGX-Spark/tree/150cbaeb8fb40f01efefd68b883e657899796107)补丁应用在 [jesdga95 的 Basalt ed381d20](https://github.com/jesdga95/basalt/commit/ed381d20abdf0fc5a2edab29a1495b9e787f38e5)，用 CUDA 13.4 标准工具链构建。使用本机 RadixArk NVFP4 与 Q8_0 PLE，INT8 KV、DFlash2 8、动态视觉、1M 单路上限、最多 4 路。未验证等效 300 万共享池。作者的 304.7 token/s 为高重复结构化输出，采用不同打包权重和 cubit 编译优化。两组社区对照反映了本机适配后的效果，不能据此否定原作者的成绩。
- 中文草稿对照单独使用 [momokokong 的 DFlash2 TC-v1](https://huggingface.co/momokokong/Qwen4-35B-A3B-Dflash2-TC-v1/tree/ebf05aa89a34623563b950db74524a3b23811bae)。[原作者的实验](https://github.com/momokokong/Qwen4-35B-A3B-Dflash2-TC-v1)以繁体中文为主，并关闭了目标模型的推理。本机保持 `8949734`、原版 FastQ 主模型、PLE、模板、默认自适应成本和 `xhigh`，仅替换草稿，测试简体中文及混合任务。两套草稿均有 81 个相同名称、形状与类型的张量。用 `--source dflash2=/draft --components dflash2 --recipe qwen3_8_flash_next_dflash2` 在 CPU 转换，TC-v1 的原始 safetensors 和本机转换文件 SHA-256 分别为 `52bd6a963f0a958ee312988fe5992b524235eff58135782eb41c2d20dbfad481` 和 `42a7714c22f34ce7e8f57ff6a47952e1ff718bc757ccc306af6db84038407fc3`。

## 切换对照参数

如要复测新版内核，请从上方链接的原生产版本开始，在单独的工作目录里把构建脚本的源码提交、归档 SHA-256 及镜像标签改成对应值。使用不同的快照目录，或在离线试验中设置 `QWEN4_DISK_KV=0`。同一批 FastQ 权重可复用。

| 对照 | QWEN4_INFERNIX_SPEC | QWEN4_INFERNIX_DRAFT_TOKENS | QWEN4_INFERNIX_NGRAM_DRAFTS | INFERNIX_DFLASH_DRAFT_COST |
|---|---|---|---:|---|
| 原版和新版内核默认 | dflash2 | auto | 0 | 未设置 |
| DFlash2 自适应成本 | dflash2 | auto | 0 | 0.10 或 0.23 |
| DFlash2 叠加 n-gram | dflash2 | auto | 31 | 未设置 |
| MTP 叠加 n-gram | mtp | auto | 31 | 未设置 |

改动成本参数时还要在测试用的 `serve-infernix.sh` 的 Docker 参数区添加 `--env INFERNIX_DFLASH_DRAFT_COST`，并向启动脚本导出环境变量。隔离测试实例只在本机环回地址提供服务。

## 复现与边界

在含有本轮测试脚本的仓库根目录运行。每次运行前选定对应的引擎和模型，保持其他业务空闲。脚本仅向已启动的服务发送合成请求，使用 Chat Completions 流式接口，默认从本机读取 API key。

```bash
python3 bench-spark.py --label screen --window 1 --answer 1 --shortlist --long 0 >screen.jsonl
python3 bench-spark.py --label repeat --window 2 --answer 2 --long 2 >repeat.jsonl
python3 bench-spark.py --report benchmarks/gb10-dec13/*.jsonl
python3 -m unittest discover -s tests
```

- 请求固定 `temperature=0`，同时在顶层和模板参数传入 `reasoning_effort=xhigh`。记录推理事件与正文事件，无法保证跨引擎推理预算的内部实现完全一致。两次预热不参与汇总。最早的原版基线固定窗口和四路跑三轮，其余完整对照各跑两轮。
- 单发速度取到达首个非空增量至最后一个非空增量之间的输出 token 数除以秒数。若首包提供连续用量就扣除首包 token，否则使用最终用量估计，短输出可能偏高。每题先取多轮中位数，再跨题取几何平均。计入推理和正文，固定窗口常在推理阶段就到达上限。正文流速和首 token 时间在原始记录中分别保留。
- 四路同时提交四种不同提示，合计 token 数除以最早首包至最晚末包的时间，跨轮取中位数。早期 [768 token 四路同题测试](https://github.com/keplerzip/dgx-qwen4-35b-a3b/blob/7de7349a67272df6406e4c233a94f948408fb466/benchmarks/gb10-adaptive/README.md)的题型、长度和聚合方式不同。
- 仅用关键词、算术结果和 Python 语法树做基本校验，不执行生成的代码。简短固定样本不足以证明精度等价或速度差具有统计显著性。脚本保留计数、时间与合成正文的摘要，不保存推理或正文原文。
