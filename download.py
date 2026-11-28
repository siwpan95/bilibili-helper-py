#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""B站视频下载 · 命令行入口（v2.2 新增）

复用 GUI 同款 Playwright 引擎，支持登录态持久化：
    --profile 指定的目录会保存浏览器 profile（Cookie/LocalStorage）。
    首次用 --show-browser 在弹出的浏览器里登录 B站，之后所有
    无头下载都会自动复用登录态（可拿 1080P / 会员视频）。

用法：
    python download.py <链接或BV号> [更多链接...] [选项]

示例：
    # 无登录快速下载（480P 上限，B站对未登录会话的档位限制）
    python download.py BV1MJySzUEDn

    # 登录一次（弹出浏览器手动登录，登录态存入 browser_profile/）
    python download.py BV1MJySzUEDn --show-browser

    # 之后无头下载即复用登录态（1080P / 会员）
    python download.py BV1MJySzUEDn -q 1080P

    # 批量 + 指定输出目录 + 代理
    python download.py BV1xx1 BV1xx2 -o D:/videos -q 最佳质量 --proxy http://127.0.0.1:7890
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

ROOT = Path(__file__).resolve().parent
DEFAULT_PROFILE = ROOT / "browser_profile"

QUALITIES = ["最佳质量", "1080P", "720P", "480P", "仅音频"]


def main(argv: list | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="download.py",
        description="B站视频下载（Playwright 引擎，支持登录态持久化）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="登录流程：首次加 --show-browser 在弹出窗口登录 → 之后无头下载自动复用。",
    )
    parser.add_argument("urls", nargs="+", help="B站链接 / BV号（多个空格分隔）")
    parser.add_argument("-o", "--output-dir", default=str(ROOT / "output"),
                        help=f"输出目录（默认 {ROOT / 'output'}）")
    parser.add_argument("-q", "--quality", default="最佳质量", choices=QUALITIES,
                        help="清晰度（默认 最佳质量）")
    parser.add_argument("--show-browser", action="store_true",
                        help="显示浏览器窗口（用于首次登录）")
    parser.add_argument("--profile", default=str(DEFAULT_PROFILE),
                        help="浏览器 profile 目录，保存登录态（默认 <仓根>/browser_profile；传 none 禁用）")
    parser.add_argument("--timeout", type=int, default=30,
                        help="页面加载超时秒数（默认 30）")
    parser.add_argument("--proxy", default=None,
                        help="代理地址（http/https/socks5://host:port）")
    parser.add_argument("--no-separate", action="store_true",
                        help="不单独保留分离的视频/音频流（默认保留）")

    args = parser.parse_args(argv)

    user_data_dir = None
    if args.profile and args.profile.lower() != "none":
        user_data_dir = str(Path(args.profile).resolve())

    if args.proxy and not args.proxy.startswith(("http://", "https://", "socks5://")):
        print(f"❌ 无效的代理协议：{args.proxy}（支持 http:// https:// socks5://）", file=sys.stderr)
        return 2

    from engine.bilibili_engine import BilibiliEngine

    engine_kwargs = {
        'headless': not args.show_browser,
        'timeout': args.timeout,
        'save_separate_streams': not args.no_separate,
    }
    if user_data_dir:
        engine_kwargs['user_data_dir'] = user_data_dir
    if args.proxy:
        engine_kwargs['proxy'] = args.proxy

    ok_count = 0
    total = len(args.urls)
    for i, url in enumerate(args.urls, 1):
        print(f"\n{'=' * 50}\n[{i}/{total}] {url}\n{'=' * 50}")
        engine = BilibiliEngine(
            log_callback=print,
            progress_callback=lambda p, t: print(f"\r  进度：{p:.1f}%  {t}", end='', flush=True),
            status_callback=lambda s: print(f"\n状态：{s}"),
            **engine_kwargs,
        )
        if engine.download(url, args.output_dir, quality=args.quality, **engine_kwargs):
            ok_count += 1
        else:
            print(f"❌ [{i}/{total}] 下载失败：{url}")

    print(f"\n完成：成功 {ok_count}/{total}")
    if user_data_dir and args.show_browser:
        print(f"💡 登录态已保存到 {user_data_dir}，下次无需 --show-browser")
    return 0 if ok_count == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
