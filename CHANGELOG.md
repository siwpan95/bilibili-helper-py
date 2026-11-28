# Changelog

本项目所有值得注意的变更都会记录在此文件中。

格式基于 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)，版本号遵循 [语义化版本](https://semver.org/lang/zh-CN/)。

## [2.2.0] - 2026-11-28

### Added

- **封面获取功能**（`engine/cover_fetcher.py` + `cover.py` + GUI「获取封面」按钮）：
  - 走官方公开接口 `api.bilibili.com/x/web-interface/view`，无需登录，提取封面原图（去除 CDN `@...` 缩略参数）。
  - 自动请求 `x/frontend/finger/spi` 获取 `buvid3` 匿名指纹，规避 2026 年起对裸请求的 HTTP 412 风控。
  - 命中 HTTP 412 或业务码 `-352/-412/-509/-799` 时自动清指纹重试一次。
  - 支持完整链接 / 纯 BV 号 / `b23.tv` 短链（自动跟随跳转解析）；批量获取自动限速（默认 1s/个）。
- 单元测试 `tests/test_cover_fetcher.py`（15 例，含风控重试 mock 用例）。
- **命令行下载入口** `download.py`：清晰度/输出目录/代理/超时全参数化，支持登录态持久化（`--profile` + `--show-browser`）。
- **引擎登录态持久化**（`bilibili_engine.py`）：`user_data_dir` 参数走 `launch_persistent_context`，登录态跨会话保存（修复 README 原先"登录状态会被保留"与实现不符的问题）。
- **播放数据获取加固**：等待循环轮询页面 `window.__playinfo__` 优先、网络拦截兜底——持久化 profile 下 `/playurl` 请求可能被 Service Worker 接管导致监听失效，页面内嵌数据两种模式均可靠。
- 撤销 README「已不再维护/Archived」归档横幅（2026-11-28 全哥指令，恢复维护）。

## [1.0.0] - 2026-08-27

### Added

- 首个发行版：Windows 可执行程序（PyInstaller，Python 3.14）。
- 发布面：gitee [siwpan/bilibili-helper-py](https://gitee.com/siwpan/bilibili-helper-py) release `v1.0.0`（B站视频下载助手 v1.0.0）。