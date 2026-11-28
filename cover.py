#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""B站封面获取 · 独立命令行入口（v2.2 新增）

用法：
    python cover.py <B站链接或BV号> [更多链接...] [-o 输出目录] [--interval 秒]

示例：
    python cover.py BV1xx411c7mD
    python cover.py https://www.bilibili.com/video/BV1xx411c7mD
    python cover.py https://b23.tv/xxxxx -o D:/covers
    python cover.py BV1xx1 BV1xx2 BV1xx3            （批量，自动限速）
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

# 编码修复（与 main.py 同款，Windows 中文控制台）
if sys.version_info >= (3, 7):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')

sys.path.insert(0, str(Path(__file__).resolve().parent))

from engine.cover_fetcher import BilibiliCoverFetcher, extract_video_id


def main(argv: list | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="cover.py",
        description="B站视频封面获取（官方公开 API，无需登录）",
    )
    parser.add_argument("urls", nargs="+", help="B站链接 / 纯 BV 号 / b23.tv 短链接")
    parser.add_argument("-o", "--output-dir", default=str(Path(__file__).resolve().parent / "output"),
                        help="封面保存目录（默认 <仓根>/output）")
    parser.add_argument("--interval", type=float, default=1.0,
                        help="批量请求间隔秒数（默认 1.0，防风控）")
    args = parser.parse_args(argv)

    # 预校验，坏的输入直接报出来
    bad = []
    for u in args.urls:
        valid, _vid, err = extract_video_id(u)
        if not valid:
            bad.append((u, err))
    if bad:
        for u, err in bad:
            print(f"❌ 无法识别：{u}\n   原因：{err}", file=sys.stderr)
        return 2

    fetcher = BilibiliCoverFetcher(log_callback=print, batch_interval=args.interval)
    results = fetcher.fetch_covers(args.urls, args.output_dir)
    return 0 if len(results) == len(args.urls) else 1


if __name__ == "__main__":
    raise SystemExit(main())
