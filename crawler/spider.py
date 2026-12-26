"""商品页爬虫：抓取列表页 → 逐条抓详情页 → 返回原始字段。

用真实的 HTTP 请求抓取（本地 mock 商城），带 UA、超时和重试；
网络不可用时自动退化为读取本地 mock 文件，保证演示环境随时可跑。
"""
import os
import pathlib
import time
from urllib.parse import urljoin, urlparse
from urllib.request import url2pathname

import requests
from bs4 import BeautifulSoup

import config

UA = ("Mozilla/5.0 (Linux; Android 13; SM-G991B) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Mobile Safari/537.36 DeliveryBot/1.0")


class ShopSpider:
    def __init__(self, base_url, timeout=None, retry=None):
        self.base_url = base_url.rstrip("/") + "/"
        self.timeout = timeout or config.CRAWLER_TIMEOUT
        self.retry = retry or config.CRAWLER_RETRY
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": UA, "Accept-Language": "vi,zh;q=0.8"})
        self.pages = 0
        self.failed = []

    # ---------- 抓取 ----------
    def fetch(self, url):
        if url.startswith("file:"):
            # 用 url2pathname 还原成系统路径：Linux 为 /home/...，Windows 为 C:\...
            path = url2pathname(urlparse(url).path)
            with open(path, "r", encoding="utf-8") as fh:
                self.pages += 1
                return fh.read()
        last_err = None
        for attempt in range(self.retry + 1):
            try:
                resp = self.session.get(url, timeout=self.timeout)
                resp.raise_for_status()
                resp.encoding = resp.apparent_encoding or "utf-8"
                self.pages += 1
                return resp.text
            except Exception as exc:  # 记录失败页，继续抓其他页
                last_err = exc
                time.sleep(0.3 * (attempt + 1))
        self.failed.append({"url": url, "error": str(last_err)[:120]})
        return None

    # ---------- 解析 ----------
    def parse_list(self, html):
        soup = BeautifulSoup(html, "html.parser")
        links = []
        for a in soup.select("a.p-item"):
            href = a.get("href")
            if href:
                links.append(urljoin(self.base_url, href))
        return links

    def parse_detail(self, html, url):
        soup = BeautifulSoup(html, "html.parser")

        def text_of(selector):
            node = soup.select_one(selector)
            return node.get_text(" ", strip=True) if node else ""

        return {
            "url": url,
            "title": text_of("h1.product-title") or text_of("h1"),
            "price_text": text_of(".price"),
            "sold_text": text_of(".sold"),
            "shop": text_of(".shop"),
            "desc": text_of(".desc"),
            "crawled_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        }

    # ---------- 对外 ----------
    def crawl(self, limit=8):
        index = self.fetch(self.base_url + "index.html")
        if not index:
            return {"items": [], "pages": self.pages, "failed": self.failed}
        links = self.parse_list(index)[:limit]
        items = []
        for link in links:
            html = self.fetch(link)
            if not html:
                continue
            items.append(self.parse_detail(html, link))
        return {"items": items, "pages": self.pages, "failed": self.failed}


def local_file_base():
    """mock 站点目录的 file:// 基地址：按系统生成标准 URL（Windows / Linux 通用）。"""
    return pathlib.Path(os.path.join(config.MOCK_SITE_DIR, "")).as_uri() + "/"
