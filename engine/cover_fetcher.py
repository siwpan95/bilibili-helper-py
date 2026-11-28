"""
B站封面获取模块（v2.2 新增）

调研结论（2026-11-28，联网核实）：
- 接口：GET https://api.bilibili.com/x/web-interface/view?bvid=BVxxx（公开、无需登录）
  返回 data.pic 为封面 URL（i0.hdslb.com/bfs/archive/xxx.jpg），无防盗链、无过期签名。
  去掉 URL 中 "@..." 尾巴（如 @672w_378h_1c.png）即原图。
- 风控（关键，2026 现状）：
  * 缺 buvid3 匿名指纹 cookie 时，view 接口会返回 HTTP 412（text/html 风控页）。
  * 解法：先请求 https://api.bilibili.com/x/frontend/finger/spi 获取 buvid3/buvid4，
    写入 cookie 后再请求 view 接口。
  * 命中 HTTP 412 或 code ∈ {-352, -412, -509, -799} 时：清空 cookie、重取指纹、重试一次。
  * 请求头需真实浏览器 UA + Referer: https://www.bilibili.com/。
  * 批量请求需限速（每个视频间隔 >= 1 秒），高频会被 -352/-412 频控。
- 图片 CDN（i0.hdslb.com）：无防盗链，但建议带 UA 请求。
"""

from __future__ import annotations

import logging
import re
import time
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import urlparse

import requests

logger = logging.getLogger(__name__)
if not logger.handlers:
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s'))
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)

# ============================================================
# 常量
# ============================================================
VIEW_API = "https://api.bilibili.com/x/web-interface/view"
FINGER_SPI_API = "https://api.bilibili.com/x/frontend/finger/spi"

# 命中这些业务码说明被风控，需要清指纹重试
RISK_CODES = {-352, -412, -509, -799}

BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)

# BV 号正则（与 engine/bilibili_engine.py 保持一致）
BV_PATTERN = re.compile(r'(BV[a-zA-Z0-9]{10})')


# ============================================================
# 工具函数
# ============================================================
def extract_video_id(url_or_bvid: str) -> tuple[bool, Optional[str], Optional[str]]:
    """
    从用户输入提取视频 ID。

    支持：
      - 纯 BV 号：BV1xx411c7mD
      - 完整链接：https://www.bilibili.com/video/BVxxx
      - 短链接：https://b23.tv/xxx（需网络请求跟随跳转）
      - 含 BV 号的任意 URL

    返回：(valid, video_id, error_msg)
    """
    if not url_or_bvid or not isinstance(url_or_bvid, str):
        return False, None, "输入为空"

    s = url_or_bvid.strip()

    # 纯 BV 号
    if re.fullmatch(r'BV[a-zA-Z0-9]{10}', s):
        return True, s, None

    # 含 BV 号的任意文本/URL
    m = BV_PATTERN.search(s)
    if m:
        return True, m.group(1), None

    # 短链接：需要跟随跳转拿最终 URL
    if s.lower().startswith(('http://', 'https://')):
        netloc = urlparse(s).netloc.lower()
        if 'b23.tv' in netloc:
            final_url = resolve_short_url(s)
            if final_url:
                m = BV_PATTERN.search(final_url)
                if m:
                    return True, m.group(1), None
                return False, None, f"短链接跳转后未找到 BV 号：{final_url[:80]}"
            return False, None, "短链接解析失败（网络错误或链接失效）"
        if 'bilibili.com' in netloc:
            return False, None, "B站链接中未找到 BV 号（可能是动态/直播/专栏链接）"
        return False, None, f"不支持的链接：{netloc or '未知域名'}"

    return False, None, f"无法识别的输入：{s[:60]}"


def resolve_short_url(short_url: str, timeout: int = 10) -> Optional[str]:
    """跟随 b23.tv 短链跳转，返回最终 URL（不发额外请求，只取 history 最后一跳）。"""
    try:
        resp = requests.get(
            short_url,
            headers={"User-Agent": BROWSER_UA},
            timeout=timeout,
            allow_redirects=True,
        )
        return resp.url
    except requests.exceptions.RequestException as e:
        logger.warning(f"短链接跳转失败：{e}")
        return None


def clean_pic_url(pic_url: str) -> str:
    """
    清洗封面 URL：
      - 去掉 "@..." 尺寸/格式尾巴（如 @672w_378h_1c.png、@1200w_630h_1o.webp）
      - http:// 升级为 https://
    """
    if not pic_url:
        return pic_url
    url = pic_url.split('@')[0]
    if url.startswith('http://'):
        url = 'https://' + url[len('http://'):]
    return url


def sanitize_filename(title: str, max_length: int = 80) -> str:
    """清理文件名（与 engine/bilibili_engine.py 同规则）。"""
    if not title:
        return 'bilibili_cover'
    safe = re.sub(r'[\\/*?:"<>|\n\r\t]', '', title).strip()
    if len(safe) > max_length:
        safe = safe[:max_length].strip()
    return safe or 'bilibili_cover'


def guess_image_ext(url: str) -> str:
    """从 URL 猜图片扩展名，默认 .jpg。"""
    path = urlparse(url).path.lower()
    for ext in ('.jpg', '.jpeg', '.png', '.webp', '.gif'):
        if path.endswith(ext):
            return ext
    return '.jpg'


# ============================================================
# 封面获取器
# ============================================================
class BilibiliCoverFetcher:
    """
    B站封面获取器

    工作流：
    1. （懒加载）请求 finger/spi 拿匿名指纹 buvid3/buvid4 写入 cookie —— 规避 412 风控
    2. 请求 view 接口拿 data.pic（原图 URL，去掉 @ 尾巴）
    3. 下载原图保存为 <封面_标题>.<ext>
    4. 风控命中时（HTTP 412 / code -352 等）：清指纹、重取、重试一次
    """

    def __init__(
        self,
        log_callback: Optional[Callable[[str], None]] = None,
        batch_interval: float = 1.0,
    ):
        self.log_callback = log_callback
        self.batch_interval = max(0.0, batch_interval)
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": BROWSER_UA,
            "Referer": "https://www.bilibili.com/",
            "Accept": "application/json;charset=utf-8",
        })
        self._buvid_ready = False

    def _log(self, msg: str):
        logger.info(msg)
        if self.log_callback:
            self.log_callback(str(msg))

    # ---- 指纹 ----
    def _ensure_buvid(self):
        """懒加载匿名指纹 buvid3/buvid4，规避 412 风控。失败不致命，继续裸请求。"""
        if self._buvid_ready:
            return
        try:
            resp = self.session.get(FINGER_SPI_API, timeout=10)
            resp.raise_for_status()
            body = resp.json()
            if body.get("code") == 0 and body.get("data"):
                data = body["data"]
                b3, b4 = data.get("b_3"), data.get("b_4")
                if b3:
                    self.session.cookies.set("buvid3", b3, domain=".bilibili.com")
                if b4:
                    self.session.cookies.set("buvid4", b4, domain=".bilibili.com")
                self._buvid_ready = True
                self._log("✅ 已获取匿名指纹（buvid3），风控规避就绪")
            else:
                self._log(f"⚠️ 指纹接口返回异常 code={body.get('code')}，继续裸请求", )
        except Exception as e:
            self._log(f"⚠️ 获取匿名指纹失败（不影响功能，风控概率升高）：{e}")

    def _refresh_buvid(self):
        """风控命中后：清 cookie、重取指纹。"""
        self._log("⚠️ 命中风控，清空指纹后重试...")
        self.session.cookies.clear()
        self._buvid_ready = False
        self._ensure_buvid()

    # ---- 核心接口 ----
    def get_video_info(self, video_id: str) -> Optional[dict]:
        """
        请求 view 接口拿视频信息。
        返回 data dict 或 None。含风控重试（一次）。
        """
        if not re.fullmatch(r'BV[a-zA-Z0-9]{10}', video_id or ''):
            self._log(f"❌ 无效的 BV 号：{video_id}")
            return None

        self._ensure_buvid()

        for attempt in (1, 2):
            try:
                resp = self.session.get(VIEW_API, params={"bvid": video_id}, timeout=15)

                # HTTP 412 = 风控页（text/html）
                if resp.status_code == 412 and attempt == 1:
                    self._refresh_buvid()
                    continue
                if resp.status_code != 200:
                    self._log(f"❌ view 接口 HTTP {resp.status_code}")
                    return None

                body = resp.json()

                # 业务层风控码
                code = body.get("code", 0)
                if code != 0:
                    if code in RISK_CODES and attempt == 1:
                        self._refresh_buvid()
                        continue
                    self._log(f"❌ 接口返回 code={code}（{body.get('message', '')}）"
                              f"{'（可能被风控，稍后再试）' if code in RISK_CODES else '（视频不存在或不可见）'}")
                    return None

                data = body.get("data") or {}
                if not data.get("pic"):
                    self._log("❌ 接口返回中无封面字段（pic 为空）")
                    return None

                return data

            except requests.exceptions.RequestException as e:
                self._log(f"❌ 网络请求失败：{e}")
                return None
            except ValueError as e:
                # json 解析失败 —— 大概率收到了风控 HTML 页
                if attempt == 1:
                    self._refresh_buvid()
                    continue
                self._log(f"❌ 响应非 JSON（疑似风控页）：{e}")
                return None

        return None

    def download_cover(self, pic_url: str, save_path: Path) -> bool:
        """下载封面图到本地。hdslb CDN 无防盗链，带 UA 即可。"""
        try:
            resp = requests.get(
                pic_url,
                headers={"User-Agent": BROWSER_UA, "Referer": "https://www.bilibili.com/"},
                timeout=30,
                stream=True,
            )
            resp.raise_for_status()
            save_path.parent.mkdir(parents=True, exist_ok=True)
            written = 0
            with open(save_path, "wb") as f:
                for chunk in resp.iter_content(8192):
                    if chunk:
                        f.write(chunk)
                        written += len(chunk)
            self._log(f"✅ 封面已保存（{written // 1024} KB）：{save_path}")
            return True
        except requests.exceptions.RequestException as e:
            self._log(f"❌ 封面下载失败：{e}")
            return False
        except OSError as e:
            self._log(f"❌ 封面写入失败：{e}")
            return False

    def fetch_cover(self, url_or_bvid: str, output_dir: str) -> Optional[Path]:
        """
        单个视频封面获取（完整流程）。
        返回保存路径，失败返回 None。
        """
        valid, video_id, err = extract_video_id(url_or_bvid)
        if not valid:
            self._log(f"❌ {err}")
            return None

        self._log(f"视频 ID：{video_id}")
        info = self.get_video_info(video_id)
        if not info:
            return None

        title = info.get("title", "")
        up_name = (info.get("owner") or {}).get("name", "?")
        self._log(f"标题：{title}")
        self._log(f"UP主：{up_name}")

        pic_url = clean_pic_url(info["pic"])
        self._log(f"封面 URL：{pic_url}")

        ext = guess_image_ext(pic_url)
        safe_title = sanitize_filename(title)
        save_path = Path(output_dir) / f"封面_{safe_title}_{video_id}{ext}"

        if self.download_cover(pic_url, save_path):
            return save_path
        return None

    def fetch_covers(self, url_list: list, output_dir: str) -> list:
        """
        批量封面获取（带限速）。
        返回成功保存的路径列表。
        """
        results = []
        total = len(url_list)
        for i, item in enumerate(url_list, 1):
            self._log(f"\n[{i}/{total}] {item.strip()[:80]}")
            path = self.fetch_cover(item, output_dir)
            if path:
                results.append(path)
            # 限速：批量时每个视频间隔，避免 -352 频控
            if i < total and self.batch_interval > 0:
                time.sleep(self.batch_interval)
        self._log(f"\n完成：成功 {len(results)}/{total}")
        return results


# 便捷函数（供外部单次调用）
def fetch_cover(url_or_bvid: str, output_dir: str, **kwargs) -> Optional[Path]:
    """一次性封面获取入口。"""
    fetcher = BilibiliCoverFetcher(**kwargs)
    return fetcher.fetch_cover(url_or_bvid, output_dir)
