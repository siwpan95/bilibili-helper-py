"""engine/cover_fetcher.py 单元测试（离线，mock 网络请求）

运行：python -m pytest tests/test_cover_fetcher.py -v
     或 python -m unittest tests.test_cover_fetcher
"""
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from engine.cover_fetcher import (
    BilibiliCoverFetcher,
    clean_pic_url,
    extract_video_id,
    guess_image_ext,
    sanitize_filename,
)


class TestExtractVideoId(unittest.TestCase):
    def test_pure_bvid(self):
        valid, vid, err = extract_video_id("BV1xx411c7mD")
        self.assertTrue(valid)
        self.assertEqual(vid, "BV1xx411c7mD")
        self.assertIsNone(err)

    def test_full_url(self):
        valid, vid, _ = extract_video_id("https://www.bilibili.com/video/BV1xx411c7mD?p=3")
        self.assertTrue(valid)
        self.assertEqual(vid, "BV1xx411c7mD")

    def test_embedded_bvid(self):
        valid, vid, _ = extract_video_id("随便什么文字 BV1GJ411x7h7 嵌入")
        self.assertTrue(valid)
        self.assertEqual(vid, "BV1GJ411x7h7")

    def test_b23_short_url_mocked(self):
        """b23.tv 短链：mock 掉网络跳转，返回带 BV 的最终 URL。"""
        with patch("engine.cover_fetcher.resolve_short_url",
                   return_value="https://www.bilibili.com/video/BV1abc123456/?x=y"):
            valid, vid, err = extract_video_id("https://b23.tv/xyz")
        self.assertTrue(valid)
        self.assertEqual(vid, "BV1abc123456")

    def test_bilibili_url_without_bvid(self):
        valid, _vid, err = extract_video_id("https://www.bilibili.com/opus/123456")
        self.assertFalse(valid)
        self.assertIn("未找到 BV 号", err)

    def test_empty_input(self):
        self.assertFalse(extract_video_id("")[0])
        self.assertFalse(extract_video_id(None)[0])

    def test_other_domain(self):
        valid, _vid, err = extract_video_id("https://www.youtube.com/watch?v=x")
        self.assertFalse(valid)


class TestCleanPicUrl(unittest.TestCase):
    def test_strip_at_suffix(self):
        self.assertEqual(
            clean_pic_url("https://i0.hdslb.com/bfs/archive/x.jpg@672w_378h_1c.png"),
            "https://i0.hdslb.com/bfs/archive/x.jpg",
        )

    def test_https_upgrade(self):
        self.assertEqual(
            clean_pic_url("http://i1.hdslb.com/bfs/archive/y.jpg"),
            "https://i1.hdslb.com/bfs/archive/y.jpg",
        )

    def test_plain_url_untouched(self):
        self.assertEqual(
            clean_pic_url("https://i0.hdslb.com/bfs/archive/z.png"),
            "https://i0.hdslb.com/bfs/archive/z.png",
        )


class TestMisc(unittest.TestCase):
    def test_sanitize_filename(self):
        self.assertEqual(sanitize_filename('a/b\\c:d*e?f"g<h>i|j'), "abcdefghij")
        self.assertEqual(sanitize_filename(""), "bilibili_cover")
        self.assertEqual(len(sanitize_filename("长" * 200)), 80)

    def test_guess_image_ext(self):
        self.assertEqual(guess_image_ext("https://a/b/x.jpg"), ".jpg")
        self.assertEqual(guess_image_ext("https://a/b/x.webp"), ".webp")
        self.assertEqual(guess_image_ext("https://a/b/noext"), ".jpg")


class TestRiskRetry(unittest.TestCase):
    """风控重试逻辑。

    注意：_ensure_buvid 内部也走 session.get（finger/spi 接口），同样被 mock 拦截，
    因此 side_effect 顺序为：spi → view → (风控后) spi → view。
    """

    def _make_resp(self, status=200, body=None):
        resp = MagicMock()
        resp.status_code = status
        resp.json.return_value = body or {}
        return resp

    @staticmethod
    def _view_calls(mock_get):
        """统计参数里带 bvid 的调用（即 view 接口请求）。"""
        return [c for c in mock_get.call_args_list
                if (c.kwargs.get("params") or {}).get("bvid")]

    @patch("engine.cover_fetcher.requests.Session.get")
    def test_412_then_retry_succeeds(self, mock_get):
        view_body = {
            "code": 0,
            "data": {"bvid": "BV1xx411c7mD", "title": "t", "pic": "http://i0.hdslb.com/bfs/archive/p.jpg"},
        }
        finger_body = {"code": 0, "data": {"b_3": "buvid3-xyz", "b_4": "buvid4-abc"}}

        mock_get.side_effect = [
            self._make_resp(body=finger_body),     # 初始指纹
            self._make_resp(status=412),           # 第一次 view：412 风控
            self._make_resp(body=finger_body),     # 重取指纹
            self._make_resp(body=view_body),       # 重试 view：成功
        ]

        fetcher = BilibiliCoverFetcher(log_callback=lambda m: None)
        info = fetcher.get_video_info("BV1xx411c7mD")

        self.assertIsNotNone(info)
        self.assertEqual(info["pic"], "http://i0.hdslb.com/bfs/archive/p.jpg")
        self.assertEqual(len(self._view_calls(mock_get)), 2)  # view 共请求 2 次
        # cookie 里已写入指纹
        self.assertEqual(fetcher.session.cookies.get("buvid3"), "buvid3-xyz")

    @patch("engine.cover_fetcher.requests.Session.get")
    def test_business_risk_code_retry(self, mock_get):
        finger_body = {"code": 0, "data": {"b_3": "b3", "b_4": "b4"}}
        view_ok = {
            "code": 0,
            "data": {"bvid": "BV1xx411c7mD", "title": "t", "pic": "https://i0.hdslb.com/bfs/archive/p.jpg"},
        }

        mock_get.side_effect = [
            self._make_resp(body=finger_body),
            self._make_resp(body={"code": -352, "message": "风控"}),  # 第一次 view
            self._make_resp(body=finger_body),                        # 重取指纹
            self._make_resp(body=view_ok),                            # 重试成功
        ]

        fetcher = BilibiliCoverFetcher(log_callback=lambda m: None)
        info = fetcher.get_video_info("BV1xx411c7mD")
        self.assertIsNotNone(info)
        self.assertEqual(len(self._view_calls(mock_get)), 2)

    @patch("engine.cover_fetcher.requests.Session.get")
    def test_not_found_no_retry(self, mock_get):
        finger_body = {"code": 0, "data": {"b_3": "b3", "b_4": "b4"}}
        mock_get.side_effect = [
            self._make_resp(body=finger_body),                       # 指纹
            self._make_resp(body={"code": -404, "message": "啥都木有"}),
        ]
        fetcher = BilibiliCoverFetcher(log_callback=lambda m: None)
        info = fetcher.get_video_info("BV1xx411c7mD")
        self.assertIsNone(info)
        self.assertEqual(len(self._view_calls(mock_get)), 1)  # -404 不重试 view


if __name__ == "__main__":
    unittest.main()
