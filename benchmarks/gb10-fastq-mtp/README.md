# GB10 FastQ MTP 基准

测试日期为 2026-12-05。机器为单台 DGX Spark GB10，系统可见统一内存约 121.6 GiB，Ubuntu 24.04.5 ARM64，NVIDIA 驱动 580.178.04。容器编译器为 CUDA 13.0.88，目标架构为 `121a`。

## 对照测试

2 步和 3 步分别在同一台机器的隔离端口运行。两组使用相同的 Infernix [构建提交](https://github.com/eugene-kamenev/Infernix-dgx-spark-gb10/commit/90a49a5a0d329b6206ccd728e6a4f7e2a318bff6)、本机转换权重、NVFP4 KV、3,000,000 token GPU 预算、27 GiB 主机池、4 路调度上限和 1,048,576 token 上下文上限。两组串行测试，差异为 MTP 步数。请求通过本机 OpenAI Chat Completions SSE 发送。

每种负载预热一次并测两轮，采样温度为 0。代码、中文和英文任务每路最多生成 512 token，关闭推理。数学任务使用 `xhigh`，每路最多 1,024 token。四路测试使用客户端屏障同时发送四份相同请求。完整提示词在 [benchmark.py](../../benchmark.py)。

| 指标 | 算法 |
|---|---|
| 单发 decode | 两轮的引擎 `timings.predicted_per_second` 中位数 |
| 四路聚合 decode | 各请求输出 token 合计除以最早生成增量至最晚生成增量的时间，取两轮中位数。首个增量自带累计 token 用量时扣除对应 token |
| 四路端到端 | 各请求输出 token 合计除以批次发起至全部请求结束的用时，取两轮中位数 |

[比较汇总](comparison.json) · [MTP 2 步样本](mtp2/) · [MTP 3 步样本](mtp3/)

复测时逐个设置 `qwen4.env` 中的 `QWEN4_INFERNIX_MTP_STEPS` 为 `2` 和 `3`，每次重启服务并等待就绪，再在空闲时执行以下命令。 `--label` 中的 `STEPS` 替换为该轮步数。

```bash
for concurrency in 1 4; do
    python3 benchmark.py --key-file .secrets/upstream.env \
        --label fastq-mtpSTEPS --concurrency "$concurrency" --repeats 2 \
        --max-tokens 512 --effort none --workloads code chinese prose
    python3 benchmark.py --key-file .secrets/upstream.env \
        --label fastq-mtpSTEPS --concurrency "$concurrency" --repeats 2 \
        --max-tokens 1024 --effort xhigh --workloads math
done
```

## 生产验证

| 项目 | 测量结果 |
|---|---|
| `xhigh` 4 路，本机复测 | [342.6 tok/s decode，339.6 tok/s 含请求开销](four-loopback-xhigh.jsonl) |
| `xhigh` 4 路，公网首轮 | [278.4 tok/s decode，273.7 tok/s 含请求开销](four-public-xhigh.jsonl) |
| `xhigh` 4 路，公网复测 | [344.8 tok/s decode，339.3 tok/s 含请求开销](four-public-xhigh-recheck.jsonl) |
| Responses 带工具与长输入 | [`xhigh` 首条正文 1.94 秒，206 个正文增量跨 3.52 秒](responses-public-xhigh.jsonl) · [`low` 样本](responses-public-low.jsonl) |
| 三种协议的 JSON 和 SSE | [重复请求返回 16,852–16,855 个缓存 token](gateway-protocols.jsonl) |
| 长上下文检索 | [1,048,502 输入 token，262.38 秒，成功找回开头标记](context.jsonl) |
| SSD 前缀快照 | [启动后 27,230 个输入 token 中有 27,223 个命中](production-disk-reload.jsonl) |

公网首轮紧接 1M 检索试验，推理端也记录到该轮降速。该结果和后续复测一起保留。正式实例的首个周期快照为 2.08 GiB，写入耗时约 1.5 秒，期间引擎暂停处理。内存占用采用 `1 - MemAvailable / MemTotal`，抽样约为 88%。

## 从 RadixArk 转换

本次测试使用 [RadixArk/Qwen4-35B-A3B-NVFP4](https://www.modelscope.cn/models/RadixArk/Qwen4-35B-A3B-NVFP4)，ModelScope revision 为 `bccb3d957c23761ea00833b7c3912af3de71a805`。转换使用 Infernix 的 `qwen4_35b_a3b_fastq_rht16` 配方、text/vision/MTP 组件、131,072 行 proposal 和 screened heads，CPU 上运行 3 个 worker。另用同一 checkpoint 打包匹配的 PLE n-gram 表。

安装 ModelScope CLI 后，在构建镜像的仓库目录执行以下命令。该流程应在具备足够内存和存储空间的空闲主机上运行。

```bash
modelscope download --model RadixArk/Qwen4-35B-A3B-NVFP4 \
    --revision bccb3d957c23761ea00833b7c3912af3de71a805 \
    --local_dir "$PWD/models/RadixArk-Qwen4-35B-A3B-NVFP4"
fastq_dir="$PWD/models/RadixArk-Qwen4-35B-A3B-Infernix-FastQ"
install -d -m 0700 "$fastq_dir"
docker run --rm --pull=never --ipc=host --platform linux/arm64 \
    --mount "type=bind,source=$PWD/models/RadixArk-Qwen4-35B-A3B-NVFP4,target=/model,readonly" \
    --mount "type=bind,source=$fastq_dir,target=/out" \
    --workdir /src/infernix --entrypoint /opt/sglang/bin/python3 local/infernix-gb10:90a49a5 \
    -m tools.convert --model /model --recipe qwen4_35b_a3b_fastq_rht16 \
    --components text,vision,mtp --proposal --proposal-rows 131072 --screen-heads \
    --device cpu --workers 3 --rows-per-chunk 512 --max-buffered-bytes 8589934592 \
    --name Local-Qwen4-Mini --out /out/qwen4.infernix
./prepare-model.sh template
```

归档 SHA-256 用于识别实际测试文件，同配方重建的归档元数据可能随构建路径和打包环境变化。

| 测试资产 | SHA-256 |
|---|---|
| FastQ RHT16 权重 | `b9e4fad1305c15b22a1510a843a95945d2b7250032bf074c462cb5abbed2c089` |
| PLE n-gram 表 | `4ef2ccd5ef61496aacb826278637860537db1f142a98ec61f77d598cea265ff0` |
| 模板应用补丁后 | `65f375b182f84742f5067cad84d24c90dc5330ec5703cec912419dbb35ebc4e7` |
| 实例使用的本地镜像 ID | `baea41c0d035402896fa4611736ff3aa510409161651d6a37b1c3d1577fa5d7f` |
