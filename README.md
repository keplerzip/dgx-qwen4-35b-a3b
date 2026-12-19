# DGX Spark 上的 Qwen4-35B-A3B

单台 NVIDIA DGX Spark GB10 运行 RadixArk NVFP4 和 Infernix FastQ-RHT16。默认模型名为 `Local-Qwen4-Mini`，使用 IncoAI 自适应 DFlash2 和 n-gram 31，支持 OpenAI Chat Completions、OpenAI Responses 和 Anthropic Messages。

## 2026-12-20 生产更新

采用 Infernix GB10 `9891ac7`、IncoAI 自适应 DFlash2、n-gram 31 和 4,096 token 预填充块。生产复测固定窗口单发 **147.75 token/s**（+3.7%），六类完整回答 **210.73 token/s**（+12.9%），其中三项中文写作 180.98 token/s（-3.1%），首个正文增量的等待中位数从 7.97 秒缩短到 5.39 秒。四路混合合计 222.44 token/s（+8.4%）。这些变化均相对同日旧版基线。

三种协议均通过单次 15 张 4K 图和冷热缓存验证。公网 Responses 成功检索 1,048,503 token 输入开头的标记。Mini 的 New API 渠道删除 `reasoning.summary` 后，保留 `xhigh` 和真实推理事件，摘要字段为空。[逐项测试、运行参数与复现步骤](benchmarks/gb10-dec20/README.md)

## 2026-12-13 单发复测

10 组候选、317 个计量请求后，保留原版自适应 DFlash2。重启后，固定窗口单发 144.97 token/s，六类完整回答 197.59 token/s，三项中文写作 195.35 token/s，四路混合 205.01 token/s。调低 DFlash2 草稿成本后，完整回答达到 209.88 token/s，但中文首正文从 6.24 秒延后到 8.00 秒，12 次请求累计多等了 8.85 秒。详细数据见[单发、中文、四路混合及引擎交叉验证](benchmarks/gb10-dec13/README.md)。

## 此前的 768 token 测试

以下数值的单位为生成 token/s。单发综合和四路综合分别取数学、代码、中文和英文四项的几何平均。四路列为四个并发请求的聚合速度。

| 配置 | 单发综合 | 数学 | 代码 | 中文 | 英文 | 四路综合 | 四路中文 |
|---|---:|---:|---:|---:|---:|---:|---:|
| 原生产 MTP 2 步 | 130.21 | 160.00 | 134.23 | 128.20 | 104.41 | 289.73 | 292.54 |
| 新引擎、旧模型 MTP 2 步 | 125.13 | 147.23 | 129.59 | 118.38 | 108.55 | 273.74 | 267.85 |
| MTP 2 步 | 137.45 | 165.17 | 143.83 | 124.72 | 120.45 | 282.50 | 270.59 |
| MTP 3 步 | 132.74 | 172.53 | 129.25 | 122.28 | 113.86 | 292.39 | 280.55 |
| 自适应 MTP | 137.65 | 183.01 | 134.61 | 130.72 | 111.49 | 343.02 | 329.10 |
| 自适应 MTP + n-gram 31 | 139.47 | 191.93 | 132.36 | 133.36 | 111.68 | 347.25 | 337.10 |
| DFlash2 固定 3 步 | 130.27 | 186.56 | 122.89 | 115.05 | 109.17 | 284.25 | 263.46 |
| 自适应 DFlash2 | 141.97 | 217.06 | 138.52 | 121.39 | 111.31 | 319.41 | 286.82 |

本轮优先单发综合速度。自适应 DFlash2 的优势主要来自数学样本，中文和四路吞吐在自适应 MTP + n-gram 31 下更高。每类只有一个短输入，`xhigh` 下最多生成 768 token，包含推理。达到上限的样本不能用于比较完整回答耗时。详见[方法、逐轮结果和线上验证](benchmarks/gb10-adaptive/README.md)。此前的 [MTP 2 步和 3 步测试](benchmarks/gb10-fastq-mtp/README.md)采用了不同负载与统计口径。

## 配置

- 单请求上限为 1,048,576 token。4 路共享 NVFP4 KV 池，预算 3,000,000 token，实际对齐到 3,000,256。本轮实测 1,048,503 token 检索成功。
- PLE 表约 19.1 GiB，常驻内存。额外的 n-gram 草稿上限为 31 token，最短匹配为 8 token。预填充块为 4,096 token。FastQ 使用密集层重量化、专家 W4A4 和 NVFP4 KV，可能影响生成轨迹。
- 主机前缀缓存 21 GiB，视觉预算 131,072 token。三种协议均通过了 15 张 3840×2160 JPEG 的单请求验证。公网请求约 62 MiB，代理需允许相应大小。多图处理仍受图片尺寸、正文长度与可用内存影响。
- 前缀快照每 360 分钟到期。引擎空闲 60 秒且缓存发生变化时才写盘。写入期间新请求可取消尚未提交的保存，正常停机时写回未保存的变化。升级或切换引擎、模型和草稿模式时请用独立的 `QWEN4_INFERNIX_CACHE_DIR`，保留旧快照便于回退。
- 要复测自适应 MTP + n-gram 31，可在 `qwen4.env` 中设置 `QWEN4_INFERNIX_SPEC=mtp`、`QWEN4_INFERNIX_DRAFT_TOKENS=auto`、`QWEN4_INFERNIX_NGRAM_DRAFTS=31`，并更换快照目录。

## 部署

使用已安装 NVIDIA Container Toolkit 的 DGX Spark。脚本依赖 Bash、Git、curl、patch、OpenSSL 和 Python 3。若使用下面的 systemd 示例，将仓库放在 `/opt/dgx-qwen4-35b-a3b`。

```bash
sudo install -d -m 0755 -o "$(id -un)" /opt/dgx-qwen4-35b-a3b
git clone https://github.com/keplerzip/dgx-qwen4-35b-a3b.git /opt/dgx-qwen4-35b-a3b
cd /opt/dgx-qwen4-35b-a3b
./build-image.sh
./prepare-model.sh
cp qwen4.env.example qwen4.env
install -d -m 0700 .secrets
(umask 077; set -o noclobber; printf 'VLLM_API_KEY=%s\n' "$(openssl rand -hex 32)" > .secrets/upstream.env)
```

构建脚本固定源码提交和归档 SHA-256，默认 ARM64 SGLang 基础镜像，编译目标为 `sm_121a`，Ubuntu 包来自阿里云。模型脚本从 ModelScope 下载固定版本的主模型和 DFlash2，校验各文件并在 CPU 上转换。建议预留 100 GiB 以上可用空间给模型文件，另留 Docker 和前缀快照空间。已有对应版本的本地源时可设置绝对路径 `QWEN4_TARGET_DIR` 和 `QWEN4_DRAFT_DIR`。脚本拒绝覆盖已有的打包目录。[构建配方](Dockerfile.gb10) · [模型准备脚本](prepare-model.sh)

从旧版升级时，用新的目录打包并核对 `qwen4.env.example`。默认模型目录已加上 `-IncoAI` 后缀。若已有打包完整的旧版 FastQ 主模型，可按[本轮复测说明](benchmarks/gb10-dec20/README.md)只更换草稿。可通过 `QWEN4_INFERNIX_MODEL_DIR` 指定新目录。启用新版前保存旧镜像 ID、模型目录和配置。systemd 服务的正常停止超时已调整到 140 秒。

前台运行可用以下命令。

```bash
(set -a; source ./qwen4.env; exec ./serve-infernix.sh)
```

也可以安装 systemd 服务并随系统启动。示例用当前用户运行 Docker 容器。

```bash
sed "s/^User=qwen4$/User=$(id -un)/" deploy/qwen4.service | sudo tee /etc/systemd/system/qwen4.service >/dev/null
sudo systemctl daemon-reload
sudo systemctl enable --now qwen4.service
sudo journalctl -u qwen4.service -f
```

服务监听 `127.0.0.1:18100`。鉴权密钥由启动器写入容器内的私有 tmpfs。运行以下探测可检查三种协议、流式输出与热缓存用量。

```bash
python3 verify-api.py --url http://127.0.0.1:18100 --key-file .secrets/upstream.env --mode both --repeat-request
python3 verify-qwen4.py responses --key-file .secrets/upstream.env --effort xhigh
```

直连 Infernix 时，Responses 可用 `"reasoning":{"effort":"xhigh"}`，并为推理和正文留出足够的 `max_output_tokens`。缓存命中分别在三个接口的 `prompt_tokens_details.cached_tokens`、`input_tokens_details.cached_tokens` 和 `cache_read_input_tokens` 返回。

## 接入 New API

实际链路是客户端、HTTPS NGINX、New API、DGX 上的局域网中继、Infernix。New API 与 Infernix 同机时，可将 OpenAI 渠道的 Base URL 填为 `http://127.0.0.1:18100`。如果 New API 位于容器内，需要使用能访问中继监听地址的网络。

跨主机时，将[中继配置示例](deploy/newapi-relay.conf.example)复制成 `deploy/newapi-relay.conf`，把示例地址替换为 DGX 和 New API 的局域网地址。再安装并启用[中继服务](deploy/qwen4-newapi-relay.service)，渠道 Base URL 指向 DGX 中继的 `18100` 端口。渠道密钥取自 `.secrets/upstream.env`，模型填 `Local-Qwen4-Mini`。两个代理层均使用 `proxy_buffering off`，保留 SSE 增量。实测网关版本为 [New API v1.0.0-rc.52](https://github.com/QuantumNous/new-api/releases/tag/v1.0.0-rc.52)。

```bash
sed "s/^User=qwen4$/User=$(id -un)/" deploy/qwen4-newapi-relay.service | sudo tee /etc/systemd/system/qwen4-newapi-relay.service >/dev/null
sudo systemctl daemon-reload
sudo systemctl enable --now qwen4-newapi-relay.service
```

### 避免 Infernix 的摘要占位提示

Infernix 在收到 `reasoning.summary` 后会填入固定的英文提示。若只有 Mini 使用这个渠道，在 New API 的“参数覆盖”中添加下面的操作，并确保请求体透传处于关闭状态。已有其他操作时，将新操作追加到 `operations`，保留现有规则。

```json
{"operations":[{"mode":"delete","path":"reasoning.summary"}]}
```

这个规则保留 `reasoning.effort` 和 `response.reasoning_text.delta`。真正的摘要仍不可用，只展示摘要的客户端可能看不到思考过程。不要将原始推理当作摘要。要回退，只移除上面这条操作。`verify-summary.py` 单独报告协议检查 `protocol_ok` 和算术题的严格格式检查 `exact_answer`，两项都通过时才返回成功。通过网关运行下面的命令，检查省略摘要、`auto`、`concise` 和 `detailed` 四种请求的流式与非流式结果。脚本只记录事件计数和校验结果。

```bash
python3 verify-summary.py --url "$GATEWAY_URL" --key-file "$GATEWAY_KEY_FILE"
python3 verify-qwen4.py responses --effort xhigh --require-no-placeholder --url "$GATEWAY_URL" --key-file "$GATEWAY_KEY_FILE"
```

## 致谢

- 感谢 **IncoAI** 发布 [Qwen4-35B-A3B-DFlash2 草稿权重](https://www.modelscope.cn/models/incoai/Qwen4-35B-A3B-DFlash2)，感谢 **Eugene Kamenev** 和贡献者分享 [GB10 四路长上下文配方](https://github.com/eugene-kamenev/Infernix-dgx-spark-gb10/blob/9891ac7ecd30036d21deca74bb98f2d304a616be/recipes/qwen4-35b-a3b-1m-4lane.toml)。本次沿用本地的 NVFP4 KV 池、视觉预算和 SSD 保存策略。
- 感谢 **sojufx** 和 **Alssndr0** 分享 [SGLang 优化配方](https://github.com/sojufx/Qwen4-35B-A3B-NVFP4-DGX-Spark-Recipe/tree/2b4040ac2a0350c902c62c04aca0ff794a99e11d)与[高频词表和验证优化](https://github.com/Alssndr0/qwen4-35b-a3b-spark)，感谢 **jesdga95** 和 **Bonelli Systems** 提供 [Basalt](https://github.com/jesdga95/basalt/commit/ed381d20abdf0fc5a2edab29a1495b9e787f38e5) 与 [Wave 21 补丁](https://github.com/bonellisystems/Qwen4-35B-A3B-1x-DGX-Spark/tree/150cbaeb8fb40f01efefd68b883e657899796107)，感谢 **Eugene Kamenev** 提供[新版 GB10 内核](https://github.com/eugene-kamenev/Infernix-dgx-spark-gb10/commit/4d30f625df7389bafe02d95f844b145b9c379a1c)。感谢 **momokokong** 分享[繁体中文 DFlash2 草稿与评测方法](https://github.com/momokokong/Qwen4-35B-A3B-Dflash2-TC-v1)。
- 感谢 **Qwen 团队**发布基础模型，**RadixArk** 使用 **NVIDIA Model Optimizer** 提供 NVFP4 checkpoint 和兼容模板。[Qwen4-35B-A3B](https://huggingface.co/Qwen/Qwen4-35B-A3B) · [RadixArk NVFP4](https://www.modelscope.cn/models/RadixArk/Qwen4-35B-A3B-NVFP4) · [NVIDIA Model Optimizer](https://github.com/NVIDIA/Model-Optimizer)
- 感谢 **Wallawalla47** 及 Infernix 贡献者、**Neroued** 的 NInfer，以及 **Eugene Kamenev** 的 DGX Spark GB10 移植、FastQ-RHT16 配方和预打包模型。[Infernix](https://github.com/Wallawalla47/Infernix) · [NInfer](https://github.com/Neroued/ninfer) · [本方案构建所用的 DGX Spark 提交](https://github.com/eugene-kamenev/Infernix-dgx-spark-gb10/commit/9891ac7ecd30036d21deca74bb98f2d304a616be) · [FastQ 模型](https://huggingface.co/eugene-kamenev/Qwen4-35B-A3B-NVFP4-FastQ-RHT16-Infernix)
- 感谢 **SGLang** 提供 ARM64 基础镜像，**QuantumNous/New API** 提供网关，**NGINX** 提供 SSE 代理。[SGLang 镜像](https://hub.docker.com/r/lmsysorg/sglang) · [New API](https://github.com/QuantumNous/new-api) · [NGINX 代理模块](https://nginx.org/en/docs/http/ngx_http_proxy_module.html)

- 感谢 **RadixArk** 发布 [Qwen4 DFlash2 草稿模型](https://www.modelscope.cn/models/RadixArk/Qwen4-35B-A3B-Dflash2)，感谢 **KI-Gilde** 提供[图片后前缀缓存修复](https://github.com/AmesianX/infernix-dgx-spark/commit/87bb9ab5875d8ed6063582ec2df7d18958f3ee37)。

引擎补丁包含 Infernix 的 Apache-2.0 源码上下文。模板补丁的上下文源自 RadixArk checkpoint 中按 Apache-2.0 发布的模板。[许可文本](LICENSES/Apache-2.0.txt)
