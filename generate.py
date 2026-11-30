#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
IPTV 搜刮聚合脚本
=================
把多个「公开、合法」的 M3U 直播列表聚合成一份，去重、规范化分组，输出
playlist.m3u 供 Apple TV 上的 APTV 等播放器订阅。

设计原则
--------
1. 不内置任何盗版 / 未授权频道，只读取公开可访问的源。
2. 默认不做「剔除式测活」：GitHub Actions 的出口 IP 在海外，测活结果
   不能代表你家里的网络（很多国内流对海外 IP 有限制）。如需激进清理，
   设环境变量 CHECK_STREAMS=true。
3. 每次运行都更新 last_update.txt，保证仓库每天有提交，避免 GitHub
   因「60 天无活动」自动停用定时任务。
4. 拉取失败时不会用空文件覆盖旧列表，避免源被清空。

可配置项见下方 CONFIG 区块。
"""

from __future__ import annotations

import os
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import requests

# ============================ CONFIG ============================

# iptv-org 官方公开源（Unlicense / CC0 性质：只索引公开流，不存储任何视频）
# 分组名仅在源本身没有 group-title 时作为兜底
IPTV_ORG_SOURCES = [
    ("中国",   "https://iptv-org.github.io/iptv/countries/cn.m3u"),
    ("中国香港", "https://iptv-org.github.io/iptv/countries/hk.m3u"),
    ("中国台湾", "https://iptv-org.github.io/iptv/countries/tw.m3u"),
    ("中文",   "https://iptv-org.github.io/iptv/languages/zho.m3u"),
    ("英语",   "https://iptv-org.github.io/iptv/languages/eng.m3u"),
    ("日语",   "https://iptv-org.github.io/iptv/languages/jpn.m3u"),
    ("韩语",   "https://iptv-org.github.io/iptv/languages/kor.m3u"),
    ("新闻",   "https://iptv-org.github.io/iptv/categories/news.m3u"),
    ("体育",   "https://iptv-org.github.io/iptv/categories/sports.m3u"),
    ("电影",   "https://iptv-org.github.io/iptv/categories/movies.m3u"),
    ("少儿",   "https://iptv-org.github.io/iptv/categories/kids.m3u"),
    ("纪录片", "https://iptv-org.github.io/iptv/categories/documentary.m3u"),
]

# 你自己找到的其他「公开、合法」源。格式：(分组名, m3u 直链)
# 示例（请替换成你自己的真实地址，不要放需要账号鉴权的付费源）：
# CUSTOM_SOURCES = [("我的公开源", "https://你的域名/my-playlist.m3u")]
CUSTOM_SOURCES = []

# 同一个频道名最多保留几条线路，避免同台几十条刷屏
MAX_LINES_PER_NAME = int(os.getenv("MAX_LINES_PER_NAME", "6"))

# 可选测活；默认关闭，原因见文件头说明
CHECK_STREAMS = os.getenv("CHECK_STREAMS", "false").lower() in ("1", "true", "yes")
CHECK_WORKERS = int(os.getenv("CHECK_WORKERS", "80"))

OUTPUT = Path(os.getenv("OUTPUT_FILE", "playlist.m3u"))
STAMP = Path(os.getenv("STAMP_FILE", "last_update.txt"))

# 至少要成功拉取这么多源，否则视为异常、保留旧文件
MIN_OK_SOURCES = 3

# ================================================================

ATTR_RE = re.compile(r'([\w-]+)="([^"]*)"')
STREAM_PREFIXES = ("http://", "https://", "rtmp://", "rtsp://", "udp://")


def parse_m3u(text: str, fallback_group: str) -> list[dict]:
    """解析 M3U 文本，返回频道字典列表。"""
    channels: list[dict] = []
    pending: dict | None = None

    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue

        if line.startswith("#EXTINF:"):
            payload = line[len("#EXTINF:"):]
            attrs = dict(ATTR_RE.findall(payload))
            # 去掉属性串，剩下形如 "-1 ,频道名"，剥掉时长和逗号
            title_part = ATTR_RE.sub("", payload)
            title_part = re.sub(r"^\s*[-\d.]+\s*", "", title_part).strip()
            name = title_part.lstrip(",").strip() or attrs.get("tvg-name") or "未命名频道"
            pending = {
                "name": name,
                "url": None,
                "tvg_id": attrs.get("tvg-id", ""),
                "logo": attrs.get("tvg-logo", ""),
                "group": attrs.get("group-title") or fallback_group,
            }
            continue

        if line.startswith("#"):
            continue

        if pending is not None and line.lower().startswith(STREAM_PREFIXES):
            pending["url"] = line
            channels.append(pending)
            pending = None

    return channels


def merge(channels: list[dict]) -> list[dict]:
    """按 URL 去重 + 限制同名线路数，并做稳定排序。"""
    seen_url: set[str] = set()
    per_name: dict[str, int] = {}
    result: list[dict] = []

    for ch in channels:
        url = ch["url"]
        if not url or url in seen_url:
            continue
        seen_url.add(url)

        key = re.sub(r"\s+", "", ch["name"]).lower()
        if per_name.get(key, 0) >= MAX_LINES_PER_NAME:
            continue
        per_name[key] = per_name.get(key, 0) + 1
        result.append(ch)

    result.sort(key=lambda c: (c["group"], c["name"], c["url"]))
    return result


def check_one(ch: dict) -> bool:
    """对单条流做轻量测活（仅在 CHECK_STREAMS=true 时调用）。"""
    try:
        resp = requests.get(
            ch["url"],
            stream=True,
            timeout=(5, 10),
            headers={"User-Agent": "Mozilla/5.0 (compatible; IPTV-Check/1.0)"},
            allow_redirects=True,
        )
        ok = resp.status_code < 400
        if ok:
            ok = len(next(resp.iter_content(512), b"")) > 0
        resp.close()
        return ok
    except Exception:
        return False


def render(channels: list[dict]) -> str:
    """生成 M3U 文件文本。"""
    lines = ["#EXTM3U"]
    for ch in channels:
        name = ch["name"].replace('"', "'")
        tvg_name = name.replace('"', "'")
        logo = ch["logo"].replace('"', "")
        group = ch["group"].replace('"', "'")
        lines.append(
            '#EXTINF:-1 tvg-id="{}" tvg-name="{}" tvg-logo="{}" group-title="{}",{}'.format(
                ch["tvg_id"], tvg_name, logo, group, name
            )
        )
        lines.append(ch["url"])
    return "\n".join(lines) + "\n"


def main() -> int:
    session = requests.Session()
    session.headers.update({"User-Agent": "Mozilla/5.0 (compatible; IPTV-Aggregator/1.0)"})

    sources = IPTV_ORG_SOURCES + CUSTOM_SOURCES
    collected: list[dict] = []
    ok_sources = 0

    for label, url in sources:
        try:
            resp = session.get(url, timeout=(10, 60))
            resp.raise_for_status()
            text = resp.content.decode("utf-8", errors="replace")
            batch = parse_m3u(text, label)
            collected.extend(batch)
            ok_sources += 1
            print(f"[OK]   {label}: {len(batch)} 条")
        except Exception as exc:  # noqa: BLE001
            print(f"[FAIL] {label}: {exc}", file=sys.stderr)

    if ok_sources < MIN_OK_SOURCES or not collected:
        print(
            f"致命错误：仅成功拉取 {ok_sources}/{len(sources)} 个源，"
            f"少于阈值 {MIN_OK_SOURCES}，保留旧文件不覆盖。",
            file=sys.stderr,
        )
        return 1

    merged = merge(collected)
    print(f"去重后：{len(merged)} 条（原始 {len(collected)} 条）")

    if CHECK_STREAMS:
        print(f"开启测活，并发 {CHECK_WORKERS} ...")
        with ThreadPoolExecutor(max_workers=CHECK_WORKERS) as pool:
            flags = list(pool.map(check_one, merged))
        before = len(merged)
        merged = [ch for ch, ok in zip(merged, flags) if ok]
        print(f"测活完成：保留 {len(merged)}/{before} 条")

    if not merged:
        print("致命错误：聚合结果为空，保留旧文件不覆盖。", file=sys.stderr)
        return 1

    OUTPUT.write_text(render(merged), encoding="utf-8")
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    STAMP.write_text(f"最后更新：{now}\n频道数：{len(merged)}\n", encoding="utf-8")

    print(f"已写入 {OUTPUT}（{len(merged)} 条），{STAMP}（{now}）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
