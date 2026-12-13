# 验证开源权重 P2P 规范化打包（Canonical Packing）的确定性 Infohash

本实验对应日报条目 `2026-12-13-pirateface-canonical-packing`（PirateFace 发布的开源模型 BitTorrent 规范化打包标准 v1）。

## 实验目的

当全球不同镜像节点独立为同一个开源模型目录制作 `.torrent` 种子时，只要分片大小、文件排序方式（如全字符串排序下 `a.txt` 排在 `a/b` 之前，而按路径分量排序则相反）或填充策略略有差异，就会算出不同的 Infohash，导致 P2P 做种集群分裂。

本实验用纯 Python 标准库实现标准 v1 的核心确定性打包流程（含 `piece_length` 公式、按路径分量 UTF-8 字节排序、BEP 47 零填充、BEP 52 16 KiB Merkle 根、规范 Bencode 及 SHA-1 `btih` / SHA-256 `btmh` 计算），并在 20 个模拟独立镜像节点（随机文件系统遍历顺序 + 差异化默认分片）上对比朴素打包与规范化打包的集群收敛情况。

## 内网复现

仅依赖 Python 3 标准库，无需联网或安装第三方包：

```bash
python3 experiments/2026-12-13-canonical-weight-infohash/main.py
```

或通过仓库统一脚本运行：

```bash
python3 scripts/run_experiment.py experiments/2026-12-13-canonical-weight-infohash --out /tmp/exp_1213.json
```
