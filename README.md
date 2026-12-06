# DGX Spark 上的 Qwen4-35B-A3B

用 Infernix 在单台 NVIDIA DGX Spark 上部署 Qwen4-35B-A3B NVFP4 FastQ-RHT16。默认以 `Local-Qwen4-Mini` 提供服务，使用 2 步 MTP、1,048,576 token 单请求上下文和 4 路并发。服务原生提供 OpenAI Chat Completions、OpenAI Responses 和 Anthropic Messages。

## 性能实测

| 工作负载 | 2 步单发 | 3 步单发 | 2 步四路聚合 | 3 步四路聚合 |
|---|---:|---:|---:|---:|
| 数学推理 `xhigh` | **160.1** | 156.3 | 340.1 | **348.4** |
| Python 代码 | **152.9** | 142.1 | **342.5** | 325.5 |
| 中文长文 | **119.7** | 116.3 | **260.2** | 252.1 |
| 英文叙事 | **119.1** | 108.9 | **252.6** | 251.4 |

单位为生成 token/s。两组在同一台 GB10 上以同一份模型、镜像和请求串行测试，每项预热一次并取两轮中位数。单发采用引擎 decode 计时，四路聚合采用 SSE 生成时间窗口。[方法与原始样本](benchmarks/gb10-fastq-mtp/README.md)

采用 2 步作为生产默认配置以优先获得单发速度。正式实例通过了 1,048,502 token 的检索测试。经 New API 的公网复测中，`xhigh` 四路聚合为 344.8 tok/s。带 3 个工具的 Responses 请求首条正文在 1.94 秒到达，206 条正文增量持续推送了 3.52 秒。[生产验证数据](benchmarks/gb10-fastq-mtp/README.md#生产验证)

## 配置

- 运行环境为 DGX Spark GB10、ARM64、Ubuntu 24.04 和启用 GPU 的 Docker。构建目标为 CUDA `sm_121a`。
- GPU 使用 NVFP4 KV，配置预算 3,000,000 token，运行时对齐到 3,000,256。四路共享该池。
- PLE n-gram 表约 19.1 GiB，驻留在统一内存中。服务启用原生 MTP 和 LM head draft。
- 主机前缀池为 27 GiB，SSD 快照每 5 分钟保存一次，服务启动时恢复。实际写盘用时和请求等待见[生产验证数据](benchmarks/gb10-fastq-mtp/README.md#生产验证)。
- 该配置实测占用约 88% 可见统一内存，依据系统的 `MemAvailable` 估算。FastQ 同时使用密集层重量化、专家 W4A4、NVFP4 KV 和 `0.10` 的专家裁剪阈值，可能改变生成轨迹。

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

镜像从固定的 Infernix 提交和 ARM64 SGLang 基础镜像构建，系统包从阿里云 Ubuntu Ports 下载。可以用 `QWEN4_BASE_IMAGE` 选择同一镜像摘要的可达镜像站。模型准备脚本从上游下载约 40.3 GiB 的成对 FastQ 模型和 n-gram 文件，并校验 SHA-256。模板从 ModelScope 获取，应用一行兼容补丁，将请求中的 `reasoning_effort=none` 交给模板的 `off` 模式。[构建配方](Dockerfile.gb10) · [模型准备脚本](prepare-model.sh)

基准采用本机转换的 RadixArk 权重。上游预打包文件的 SHA-256 与测试文件不同，复测时请记录使用的来源。通过 ModelScope 获取同源 checkpoint 并重建 FastQ 的步骤见[从 RadixArk 转换](benchmarks/gb10-fastq-mtp/README.md#从-radixark-转换)。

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

Responses 请求可用 `reasoning: {"effort":"xhigh","summary":"auto"}`，并为推理和正文留出足够的 `max_output_tokens`。缓存命中分别在三个接口的 `prompt_tokens_details.cached_tokens`、`input_tokens_details.cached_tokens` 和 `cache_read_input_tokens` 返回。

## 接入 New API

实际链路是客户端、HTTPS NGINX、New API、DGX 上的局域网中继、Infernix。New API 与 Infernix 同机时，可将 OpenAI 渠道的 Base URL 填为 `http://127.0.0.1:18100`。如果 New API 位于容器内，需要使用能访问中继监听地址的网络。

跨主机时，将[中继配置示例](deploy/newapi-relay.conf.example)复制成 `deploy/newapi-relay.conf`，把示例地址替换为 DGX 和 New API 的局域网地址。再安装并启用[中继服务](deploy/qwen4-newapi-relay.service)，渠道 Base URL 指向 DGX 中继的 `18100` 端口。渠道密钥取自 `.secrets/upstream.env`，模型填 `Local-Qwen4-Mini`。两个代理层均使用 `proxy_buffering off`，保留 SSE 增量。实测网关版本为 [New API v1.0.0-rc.52](https://github.com/QuantumNous/new-api/releases/tag/v1.0.0-rc.52)。

```bash
sed "s/^User=qwen4$/User=$(id -un)/" deploy/qwen4-newapi-relay.service | sudo tee /etc/systemd/system/qwen4-newapi-relay.service >/dev/null
sudo systemctl daemon-reload
sudo systemctl enable --now qwen4-newapi-relay.service
```

## 致谢

- 感谢 **Qwen 团队**发布基础模型，**RadixArk** 使用 **NVIDIA Model Optimizer** 提供 NVFP4 checkpoint 和兼容模板。[Qwen4-35B-A3B](https://huggingface.co/Qwen/Qwen4-35B-A3B) · [RadixArk NVFP4](https://www.modelscope.cn/models/RadixArk/Qwen4-35B-A3B-NVFP4) · [NVIDIA Model Optimizer](https://github.com/NVIDIA/Model-Optimizer)
- 感谢 **Wallawalla47** 及 Infernix 贡献者、**Neroued** 的 NInfer，以及 **Eugene Kamenev** 的 DGX Spark GB10 移植、FastQ-RHT16 配方和预打包模型。[Infernix](https://github.com/Wallawalla47/Infernix) · [NInfer](https://github.com/Neroued/ninfer) · [本方案构建所用的 DGX Spark 提交](https://github.com/eugene-kamenev/Infernix-dgx-spark-gb10/commit/90a49a5a0d329b6206ccd728e6a4f7e2a318bff6) · [FastQ 模型](https://huggingface.co/eugene-kamenev/Qwen4-35B-A3B-NVFP4-FastQ-RHT16-Infernix)
- 感谢 **SGLang** 提供 ARM64 基础镜像，**QuantumNous/New API** 提供网关，**NGINX** 提供 SSE 代理。[SGLang 镜像](https://hub.docker.com/r/lmsysorg/sglang) · [New API](https://github.com/QuantumNous/new-api) · [NGINX 代理模块](https://nginx.org/en/docs/http/ngx_http_proxy_module.html)

模板补丁的上下文源自 RadixArk checkpoint 中按 Apache-2.0 发布的模板。[许可文本](LICENSES/Apache-2.0.txt)
