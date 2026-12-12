# GB10 自适应草稿测试

[汇总值](performance.json)取自同名的 `-c1.jsonl` 和 `-c4.jsonl`。每行含 `warmup` 标记、SSE 首条推理或正文时间、正文开始时间、正文事件数、结束原因和引擎计时。未保存正文、推理内容或访问凭据。

单发及四路均以首个非空增量到最后一个非空增量估算 decode 时间，四路使用整个并发批次的共同时间窗口。每类一个提示，四个位置使用相同提示。原生产基线预热后测两轮取中位数，其他候选预热后测一轮。原基线测量时段与编译有重叠。新候选的主机池为 24 GiB，最终为高分辨率图片留出空间，生产改为 21 GiB。测试差异较小的配置需要多轮重测。

```bash
for c in 1 4; do
    python3 benchmark.py --label adaptive --key-file .secrets/upstream.env \
        --concurrency "$c" --repeats 1 --effort xhigh --max-tokens 768 \
        --workloads math code chinese prose
done
```

## 运行验证

- [三种协议的 JSON 和流式缓存命中](public-three-protocols.jsonl) · [Responses xhigh](public-responses-xhigh.jsonl) · [Responses low](public-responses-low.jsonl)
- [接近 1M 的检索](context.jsonl) · [重启后 SSD 缓存命中](production-21504-disk-reloaded.jsonl)
- [Responses 15 张 4K](public-15-uhd-xhigh-final.jsonl) · [Chat 与 Messages 15 张 4K](public-chat-messages-15-uhd.jsonl)。Chat 使用热前缀。Messages 测试体关闭思考，日志中的 effort 为测试驱动器全局参数。三者的时间不能直接互比。

## 实测资产

Infernix GB10 提交为 `89497340add53dce3b7a9300bfdbf5a8f3453efb`。ModelScope 主模型为 `a2dcfef2996dde9b62aabec8a3b47b51151c967b`，草稿为 `16015839bf4aeba5744c1e8124d600c957d67210`。实测主模型复用了旧包中已核对相同的主体张量，重新打包更新的 MTP 和前端资源。公开脚本从完整源文件重新转换。卷 ID 和转换元数据会影响归档哈希，以下仅用于识别实测文件。

| 资产 | SHA-256 |
| --- | --- |
| FastQ 模型 | `a1bb253fcb2a96d19d9b46f1b573e662d64e9efe3aa5914caa1f2aaaecec98d8` |
| PLE 表 | `4ef2ccd5ef61496aacb826278637860537db1f142a98ec61f77d598cea265ff0` |
| DFlash2 配套模型 | `30cd2bd31ab13113921d9910ad14c402d11e6089281bb6ae9a878c881fbef517` |
| 聊天模板 | `e93b4174be8dbc03790690fdb26dcb69dc2a489b2f47b8f1e9e91e326ea554f6` |
