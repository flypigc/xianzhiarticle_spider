from __future__ import annotations

import argparse
import json
import mimetypes
import os
import random
import re
import shutil
import subprocess
import sys
import time
import warnings
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable
from urllib.parse import parse_qs, quote, unquote, urljoin, urlparse

warnings.filterwarnings(
    "ignore",
    message=r"urllib3 .* doesn't match a supported version!",
)

import requests
from bs4 import BeautifulSoup, NavigableString, Tag
from selenium import webdriver
from selenium.common.exceptions import WebDriverException
from selenium.webdriver.chrome.options import Options as ChromeOptions
from selenium.webdriver.chrome.service import Service as ChromeService
from selenium.webdriver.common.by import By
from selenium.webdriver.edge.options import Options as EdgeOptions
from selenium.webdriver.edge.service import Service as EdgeService
from selenium.webdriver.support.ui import WebDriverWait


SITE_ROOT = "https://xz.aliyun.com"
LIST_ENDPOINT = f"{SITE_ROOT}/news"
CATEGORY_TREE = [
    {
        "id": 26,
        "name": "社区板块",
        "childs": [
            {"id": 9, "name": "历史精选"},
            {"id": 24, "name": "渗透测试"},
            {"id": 2, "name": "漏洞分析"},
            {"id": 14, "name": "WEB安全"},
            {"id": 20, "name": "二进制安全"},
            {"id": 15, "name": "移动安全"},
            {"id": 16, "name": "IoT安全"},
            {"id": 10, "name": "企业安全"},
            {"id": 21, "name": "区块链安全"},
            {"id": 11, "name": "CTF"},
            {"id": 3, "name": "安全工具"},
        ],
    },
    {"id": 28, "name": "AI专栏", "childs": []},
    {"id": 29, "name": "招聘专区", "childs": []},
    {"id": 8, "name": "社区公告", "childs": []},
]
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/122.0.0.0 Safari/537.36"
)
REQUEST_HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": "application/json, text/plain, */*",
    "X-Requested-With": "XMLHttpRequest",
    "Referer": LIST_ENDPOINT,
}
CHALLENGE_MARKERS = ("aliyun_waf_aa", 'id="renderData"', "acw_sc__v2")
NOISE_HINTS = (
    "comment",
    "recommend",
    "related",
    "footer",
    "header",
    "aside",
    "sidebar",
    "breadcrumb",
    "share",
    "report",
    "hot",
    "rank",
    "nav",
    "tool",
)
WINDOWS_RESERVED_NAMES = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    "COM1",
    "COM2",
    "COM3",
    "COM4",
    "COM5",
    "COM6",
    "COM7",
    "COM8",
    "COM9",
    "LPT1",
    "LPT2",
    "LPT3",
    "LPT4",
    "LPT5",
    "LPT6",
    "LPT7",
    "LPT8",
    "LPT9",
}
IMAGE_EXTENSIONS = {
    ".apng",
    ".avif",
    ".bmp",
    ".gif",
    ".ico",
    ".jpeg",
    ".jpg",
    ".png",
    ".svg",
    ".tif",
    ".tiff",
    ".webp",
}
MARKDOWN_IMAGE_RE = re.compile(r"!\[(?P<alt>[^\]]*)\]\((?P<url>[^)]+)\)")
ORIGINAL_URL_RE = re.compile(r"^- 原文：(?P<url>https://xz\.aliyun\.com/news/\d+)\s*$", re.MULTILINE)
PIC_DIRNAME = "pic"
IMAGE_ACCEPT = "image/avif,image/webp,image/apng,image/svg+xml,image/*,*/*;q=0.8"
DEFAULT_IMAGE_TIMEOUT = 6.0
ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;]*m")
PROGRESS_TEXT = ""
PROGRESS_USE_COLOR = False
PACER_LAST_REQUEST_AT = 0.0
PACER_MIN_INTERVAL = 0.0
PACER_JITTER = 0.0
MARKDOWN_URL_INDEX: dict[Path, str] = {}
MARKDOWN_URL_INDEX_META: dict[Path, tuple[int, int]] = {}
MARKDOWN_URL_INDEX_DIRTY = False
MARKDOWN_URL_INDEX_FILE: Path | None = None
COOKIE_STORE_FILE: Path | None = None
ANSI_RESET = "\x1b[0m"
ANSI_GREEN = "\x1b[32m"
ANSI_BLUE = "\x1b[38;2;10;132;255m"
ANSI_YELLOW = "\x1b[33m"
ANSI_RED = "\x1b[31m"
ANSI_CYAN = "\x1b[36m"
ANSI_GRAY = "\x1b[90m"
NODE_CHALLENGE_SOLVER = r"""
const fs = require('fs');
const vm = require('vm');

const url = process.argv[1];
const html = fs.readFileSync(0, 'utf8');
const renderMatch = html.match(/<textarea id="renderData"[^>]*>([\s\S]*?)<\/textarea>/);

if (!renderMatch) {
  process.exit(2);
}

const scripts = [...html.matchAll(/<script(?:[^>]*)>([\s\S]*?)<\/script>/g)].map((match) => match[1]);
let cookieValue = '';

const context = {
  setTimeout: (fn) => { if (typeof fn === 'function') fn(); },
  clearTimeout: () => {},
  atob: (value) => Buffer.from(value, 'base64').toString('binary'),
  btoa: (value) => Buffer.from(value, 'binary').toString('base64'),
  document: {
    referrer: '',
    location: { reload: () => {} },
    getElementById: () => ({ innerHTML: renderMatch[1] }),
    get cookie() { return cookieValue ? `acw_sc__v2=${cookieValue}` : ''; },
    set cookie(value) {
      const match = /^acw_sc__v2=([^;]+)/.exec(value);
      if (match) {
        cookieValue = match[1];
      }
    },
  },
  location: { href: url, reload: () => {} },
  navigator: { userAgent: 'Mozilla/5.0' },
  console,
};

context.window = context;
const vmContext = vm.createContext(context);

for (const script of scripts) {
  try {
    vm.runInContext(script, vmContext, { timeout: 5000 });
  } catch (error) {
    // Ignore unrelated browser-only APIs while keeping cookie assignment side effects.
  }
}

if (!cookieValue) {
  process.exit(3);
}

process.stdout.write(cookieValue);
"""


@dataclass
class ArticleSummary:
    article_id: str
    title: str
    url: str
    excerpt: str
    author: str
    location: str
    published_at: str
    views: str
    category: str


@dataclass
class ArticleDetail:
    article_id: str
    title: str
    url: str
    author: str
    published_at: str
    category: str
    views: str
    excerpt: str
    body_markdown: str


class ChallengeDetectedError(RuntimeError):
    pass


def normalize_section_name(value: str) -> str:
    return re.sub(r"\s+", "", value).casefold()


def iter_category_options() -> Iterable[tuple[int, str, str, bool]]:
    for cate in CATEGORY_TREE:
        cate_id = int(cate["id"])
        cate_name = str(cate["name"])
        yield cate_id, cate_name, "", False
        for child in cate.get("childs", []):
            yield int(child["id"]), str(child["name"]), cate_name, True


def list_category_lines() -> list[str]:
    lines = ["recommend  精选文章"]
    for category_id, name, parent, is_child in iter_category_options():
        prefix = f"{parent} / " if is_child and parent else ""
        lines.append(f"{category_id}  {prefix}{name}")
    return lines


def display_width(value: str) -> int:
    value = ANSI_ESCAPE_RE.sub("", value)
    width = 0
    for char in value:
        width += 2 if ord(char) > 127 else 1
    return width


def pad_display(value: str, width: int) -> str:
    return value + " " * max(width - display_width(value), 0)


def terminal_columns(default: int = 100) -> int:
    return shutil.get_terminal_size(fallback=(default, 20)).columns


def trim_display(value: str, max_width: int, from_left: bool = False) -> str:
    if max_width <= 0:
        return ""
    chars = list(reversed(value)) if from_left else list(value)
    result: list[str] = []
    used = 0
    for char in chars:
        char_width = 2 if ord(char) > 127 else 1
        if used + char_width > max_width:
            break
        result.append(char)
        used += char_width
    if from_left:
        result.reverse()
    return "".join(result)


def ellipsize_middle(value: str, max_width: int) -> str:
    text = clean_text(str(value))
    if max_width <= 0 or display_width(text) <= max_width:
        return text
    if max_width <= 3:
        return "." * max_width
    left_width = (max_width - 3) // 2
    right_width = max_width - 3 - left_width
    left = trim_display(text, left_width)
    right = trim_display(text, right_width, from_left=True)
    return f"{left}...{right}"


def format_table(headers: tuple[str, ...], rows: list[tuple[str, ...]]) -> list[str]:
    all_rows = [headers, *rows]
    widths = [max(display_width(row[index]) for row in all_rows) for index in range(len(headers))]

    lines = [
        "  ".join(pad_display(headers[index], widths[index]) for index in range(len(headers))),
        "  ".join("-" * widths[index] for index in range(len(headers))),
    ]
    for row in rows:
        lines.append("  ".join(pad_display(row[index], widths[index]) for index in range(len(headers))))
    return lines


def format_category_table(rows: list[tuple[str, str, str]]) -> list[str]:
    return format_table(("ID", "板块", "页数"), rows)


def configure_request_pacing(args: argparse.Namespace) -> None:
    global PACER_MIN_INTERVAL, PACER_JITTER
    PACER_MIN_INTERVAL = max(0.0, float(getattr(args, "request_interval", PACER_MIN_INTERVAL)))
    PACER_JITTER = max(0.0, float(getattr(args, "request_jitter", PACER_JITTER)))


def paced_get(session: requests.Session, url: str, **kwargs) -> requests.Response:
    global PACER_LAST_REQUEST_AT
    if PACER_MIN_INTERVAL <= 0 and PACER_JITTER <= 0:
        return session.get(url, **kwargs)
    now = time.monotonic()
    interval = PACER_MIN_INTERVAL + (random.uniform(0.0, PACER_JITTER) if PACER_JITTER > 0 else 0.0)
    wait_for = PACER_LAST_REQUEST_AT + interval - now
    if wait_for > 0:
        time.sleep(wait_for)
    response = session.get(url, **kwargs)
    PACER_LAST_REQUEST_AT = time.monotonic()
    return response


def format_seconds_brief(seconds: float) -> str:
    total = max(0, int(round(seconds)))
    minutes, secs = divmod(total, 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours}h{minutes:02d}m{secs:02d}s"
    if minutes:
        return f"{minutes}m{secs:02d}s"
    return f"{secs}s"


def configure_stdio() -> None:
    global PROGRESS_USE_COLOR
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    PROGRESS_USE_COLOR = bool(getattr(sys.stdout, "isatty", lambda: False)())
    if PROGRESS_USE_COLOR and os.name == "nt":
        try:
            import ctypes

            kernel32 = ctypes.windll.kernel32
            handle = kernel32.GetStdHandle(-11)
            mode = ctypes.c_uint32()
            if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
                kernel32.SetConsoleMode(handle, mode.value | 0x0004)
        except Exception:
            PROGRESS_USE_COLOR = False


def colorize(value: str, color: str) -> str:
    if not PROGRESS_USE_COLOR:
        return value
    return f"{color}{value}{ANSI_RESET}"


def format_tag(tag: str, color: str) -> str:
    return colorize(f"[{tag}]", color)


def format_target(value: object, prefix_width: int = 0, minimum_width: int = 24) -> str:
    return clean_text(str(value))


def format_markdown_name(path: Path) -> str:
    return clean_text(path.name)


def force_utf8_response(response: requests.Response) -> requests.Response:
    response.encoding = "utf-8"
    return response


def build_list_params(
    page: int,
    news_type: str,
    category: int = 0,
    cate_id: int = 0,
) -> dict[str, str | int]:
    params: dict[str, str | int] = {"isAjax": "true", "type": news_type, "page": page}
    if news_type == "category":
        params["category"] = cate_id or category
        if cate_id:
            params["cate_id"] = cate_id
    return params


def parse_total_pages(payload: dict) -> int:
    html_fragment = payload.get("data", "")
    if not html_fragment:
        return 0

    pagination_html = payload.get("pagination", "")
    if not pagination_html:
        return 1

    soup = BeautifulSoup(pagination_html, "lxml")
    pages = {1}
    for link in soup.select("a[href]"):
        parsed = urlparse(link.get("href", ""))
        page_values = parse_qs(parsed.query).get("page", [])
        for value in page_values:
            if value.isdigit():
                pages.add(int(value))

        text = clean_text(link.get_text(" ", strip=True))
        if text.isdigit():
            pages.add(int(text))
    return max(pages)


def fetch_list_page_count(
    session: requests.Session,
    news_type: str,
    category: int = 0,
    cate_id: int = 0,
) -> int:
    response = paced_get(
        session,
        LIST_ENDPOINT,
        params=build_list_params(1, news_type, category, cate_id),
        headers=REQUEST_HEADERS,
        timeout=20,
    )
    force_utf8_response(response)
    response.raise_for_status()
    return parse_total_pages(response.json())


def list_category_lines_with_page_counts(session: requests.Session) -> list[str]:
    rows: list[tuple[str, str, str]] = []

    try:
        recommend_pages = fetch_list_page_count(session, "recommend")
        rows.append(("recommend", "精选文章", f"{recommend_pages}页"))
    except Exception as exc:  # noqa: BLE001
        rows.append(("recommend", "精选文章", f"获取失败：{exc}"))

    for category_id, name, parent, is_child in iter_category_options():
        prefix = f"{parent} / " if is_child and parent else ""
        cate_id = category_id if is_child else 0
        try:
            pages = fetch_list_page_count(session, "category", category_id, cate_id)
            rows.append((str(category_id), f"{prefix}{name}", f"{pages}页"))
        except Exception as exc:  # noqa: BLE001
            rows.append((str(category_id), f"{prefix}{name}", f"获取失败：{exc}"))
    return format_category_table(rows)


def plain_category_lines() -> list[str]:
    rows = [("recommend", "精选文章", "-")]
    for category_id, name, parent, is_child in iter_category_options():
        prefix = f"{parent} / " if is_child and parent else ""
        rows.append((str(category_id), f"{prefix}{name}", "-"))
    return format_category_table(rows)


def build_category_choices(session: requests.Session) -> list[dict[str, str | int]]:
    choices: list[dict[str, str | int]] = []

    try:
        recommend_pages = fetch_list_page_count(session, "recommend")
        recommend_page_text = f"{recommend_pages}页"
    except Exception as exc:  # noqa: BLE001
        recommend_page_text = f"获取失败：{exc}"
    choices.append(
        {
            "id": "recommend",
            "name": "精选文章",
            "pages": recommend_page_text,
            "news_type": "recommend",
            "category": 0,
            "cate_id": 0,
        }
    )

    for category_id, name, parent, is_child in iter_category_options():
        label = f"{parent} / {name}" if is_child and parent else name
        cate_id = category_id if is_child else 0
        try:
            pages = fetch_list_page_count(session, "category", category_id, cate_id)
            page_text = f"{pages}页"
        except Exception as exc:  # noqa: BLE001
            page_text = f"获取失败：{exc}"
        choices.append(
            {
                "id": str(category_id),
                "name": label,
                "pages": page_text,
                "news_type": "category",
                "category": category_id,
                "cate_id": cate_id,
            }
        )
    return choices


def format_category_choices(choices: list[dict[str, str | int]]) -> list[str]:
    rows = [(str(choice["id"]), str(choice["name"]), str(choice["pages"])) for choice in choices]
    return format_category_table(rows)


def resolve_section(section: str) -> tuple[str, int, int, str]:
    section = clean_text(section)
    normalized = normalize_section_name(section)
    if normalized in {"recommend", "精选", "精选文章"}:
        return "recommend", 0, 0, "精选文章"

    matches: list[tuple[int, str, str, bool]] = []
    for option in iter_category_options():
        category_id, name, parent, _is_child = option
        if section.isdigit() and int(section) == category_id:
            matches.append(option)
        elif normalized == normalize_section_name(name):
            matches.append(option)
        elif parent and normalized == normalize_section_name(f"{parent}/{name}"):
            matches.append(option)
        elif parent and normalized == normalize_section_name(f"{parent}{name}"):
            matches.append(option)

    if not matches:
        available = "\n".join(f"  {line}" for line in list_category_lines())
        raise ValueError(f"Unknown section: {section}\nAvailable sections:\n{available}")
    if len(matches) > 1:
        names = ", ".join(f"{item[1]}({item[0]})" for item in matches)
        raise ValueError(f"Ambiguous section: {section}. Matches: {names}")

    category_id, name, parent, is_child = matches[0]
    cate_id = category_id if is_child else 0
    label = f"{parent} / {name}" if parent and is_child else name
    return "category", category_id, cate_id, label


def resolve_list_mode(args: argparse.Namespace) -> tuple[str, int, int, str]:
    if args.section:
        return resolve_section(args.section)

    if args.type == "recommend":
        return "recommend", 0, 0, "精选文章"

    category = int(args.category or 0)
    cate_id = int(args.cate_id or 0)
    if cate_id:
        # The current Xianzhi frontend sends child-board requests as
        # category=<child id>&cate_id=<child id>, not parent+child.
        category = cate_id
    label = f"category={category}" + (f", cate_id={cate_id}" if cate_id else "")
    return "category", category, cate_id, label


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Scrape Xianzhi Community articles and save them as Markdown. "
            "The list is loaded through the public AJAX endpoint, and the "
            "article body is rendered with Selenium."
        )
    )
    parser.add_argument("--interactive", "-i", action="store_true", help="Open an interactive command-line wizard.")
    parser.add_argument(
        "--repair-filenames",
        action="store_true",
        help="Scan saved Markdown files, fetch real article titles, and rename wrong filenames.",
    )
    parser.add_argument(
        "--repair-allow-detail",
        dest="repair_allow_detail",
        action="store_true",
        default=True,
        help="Allow repair mode to fetch original detail pages. Enabled by default; kept for CLI compatibility.",
    )
    parser.add_argument(
        "--no-repair-allow-detail",
        dest="repair_allow_detail",
        action="store_false",
        help="Disable detail-page fetching during repair mode.",
    )
    parser.add_argument("--start-page", type=int, default=1, help="First list page to fetch.")
    parser.add_argument("--pages", type=int, default=1, help="How many list pages to scrape.")
    parser.add_argument(
        "--type",
        choices=("recommend", "category"),
        default="recommend",
        help="List mode used by https://xz.aliyun.com/news.",
    )
    parser.add_argument("--category", type=int, default=0, help="Category id for type=category.")
    parser.add_argument(
        "--cate-id",
        type=int,
        default=0,
        help="Child category id for type=category. Current Xianzhi uses this as both category and cate_id.",
    )
    parser.add_argument(
        "--section",
        "--board",
        dest="section",
        default="",
        help="Section name or id, e.g. 精选文章, 社区板块, 渗透测试, WEB安全, AI专栏, 24.",
    )
    parser.add_argument("--list-categories", action="store_true", help="Print available section ids and exit.")
    parser.add_argument("--max-articles", type=int, default=0, help="Stop after this many articles. 0 means no limit.")
    parser.add_argument("--delay", type=float, default=0.0, help="Seconds to sleep between article fetches.")
    parser.add_argument(
        "--request-interval",
        type=float,
        default=0.0,
        help="Minimum seconds between outbound HTTP requests made by this script.",
    )
    parser.add_argument(
        "--request-jitter",
        type=float,
        default=0.0,
        help="Extra random delay range added to each outbound HTTP request.",
    )
    parser.add_argument(
        "--challenge-cooldown",
        type=float,
        default=1800.0,
        help="Suggested cooldown in seconds after the site starts returning access verification pages.",
    )
    parser.add_argument(
        "--no-resume",
        dest="resume",
        action="store_false",
        help="Do not load any saved checkpoint for crawl/repair runs.",
    )
    parser.add_argument(
        "--clear-checkpoint",
        action="store_true",
        help="Clear the saved checkpoint for the selected crawl/repair mode before starting.",
    )
    parser.set_defaults(resume=True, clear_checkpoint=False)
    parser.add_argument(
        "--output-dir",
        default="xianzhi_md",
        help="Directory where Markdown files are saved.",
    )
    parser.add_argument(
        "--flat-output",
        action="store_true",
        help="Save Markdown files directly under output-dir instead of grouping them by category.",
    )
    parser.add_argument(
        "--browser",
        choices=("auto", "edge", "chrome"),
        default="auto",
        help="Browser used by Selenium for article rendering.",
    )
    parser.add_argument("--driver-path", default="", help="Explicit path to msedgedriver.exe or chromedriver.exe.")
    parser.add_argument("--headless", action="store_true", help="Run the browser in headless mode.")
    parser.add_argument(
        "--browser-user-data-dir",
        default="",
        help="Optional Chrome/Edge user data dir. Use this only when you need an existing verified browser profile.",
    )
    parser.add_argument(
        "--browser-profile-directory",
        default="",
        help="Optional Chrome/Edge profile directory name, e.g. Default or Profile 1.",
    )
    parser.add_argument(
        "--no-manual-challenge",
        dest="manual_challenge",
        action="store_false",
        help="Do not pause for manual Aliyun verification when the browser sees a challenge page.",
    )
    parser.set_defaults(manual_challenge=True)
    parser.add_argument("--timeout", type=int, default=45, help="Article render timeout in seconds.")
    parser.add_argument(
        "--image-timeout",
        type=float,
        default=DEFAULT_IMAGE_TIMEOUT,
        help="Image download connection timeout in seconds.",
    )
    parser.add_argument(
        "--no-repair-existing",
        dest="repair_existing",
        action="store_false",
        help="Skip already-saved Markdown files directly instead of checking and repairing image links.",
    )
    parser.set_defaults(repair_existing=True)
    parser.add_argument("--overwrite", action="store_true", help="Overwrite existing Markdown files.")
    parser.add_argument("--list-only", action="store_true", help="Fetch only the article list without opening detail pages.")
    return parser.parse_args()


def prompt_text(label: str, default: str = "") -> str:
    suffix = f" [{default}]" if default else ""
    value = input(f"{label}{suffix}: ").strip()
    return value or default


def prompt_int(label: str, default: int, minimum: int | None = None) -> int:
    while True:
        raw = prompt_text(label, str(default))
        try:
            value = int(raw)
        except ValueError:
            print(f"{format_tag('-', ANSI_RED)} 请输入整数。")
            continue

        if minimum is not None and value < minimum:
            print(f"{format_tag('-', ANSI_RED)} 请输入大于等于 {minimum} 的整数。")
            continue
        return value


def prompt_float(label: str, default: float, minimum: float | None = None) -> float:
    while True:
        raw = prompt_text(label, str(default))
        try:
            value = float(raw)
        except ValueError:
            print(f"{format_tag('-', ANSI_RED)} 请输入数字。")
            continue

        if minimum is not None and value < minimum:
            print(f"{format_tag('-', ANSI_RED)} 请输入大于等于 {minimum} 的数字。")
            continue
        return value


def prompt_bool(label: str, default: bool = False) -> bool:
    hint = "Y/n" if default else "y/N"
    while True:
        raw = input(f"{label} [{hint}]: ").strip().lower()
        if not raw:
            return default
        if raw in {"y", "yes", "1", "true", "是"}:
            return True
        if raw in {"n", "no", "0", "false", "否"}:
            return False
        print(f"{format_tag('-', ANSI_RED)} 请输入 y 或 n。")


def prompt_choice(label: str, choices: tuple[str, ...], default: str) -> str:
    joined = "/".join(choices)
    while True:
        value = prompt_text(f"{label} ({joined})", default)
        if value in choices:
            return value
        print(f"{format_tag('-', ANSI_RED)} 可选值：{joined}")


def print_interactive_section(title: str, detail: str = "") -> None:
    print("")
    print(f"{format_tag('+', ANSI_CYAN)} {title}")
    if detail:
        print(f"    {detail}")


def display_category_choices(choices: list[dict[str, str | int]]) -> None:
    print_interactive_section("可选板块", "输入 ID、板块名称，或输入 ? 重新显示此列表")
    for line in format_category_choices(choices):
        print(line)


def prompt_section_choice(
    choices: list[dict[str, str | int]],
    default: str,
) -> tuple[str, str]:
    while True:
        section = prompt_text("选择板块 ID / 名称 / recommend / ?", default)
        if clean_text(section).lower() in {"?", "list", "ls"}:
            display_category_choices(choices)
            continue
        try:
            _news_type, _category, _cate_id, section_label = resolve_section(section)
        except ValueError as exc:
            print(f"{format_tag('-', ANSI_RED)} {exc}")
            continue
        return section, section_label


def summarize_interactive_args(args: argparse.Namespace, section_label: str) -> list[tuple[str, str]]:
    output_path = str(Path(args.output_dir).expanduser().resolve())
    rows = [
        ("板块", section_label),
        ("起始页", str(args.start_page)),
        ("抓取页数", str(args.pages)),
        ("最多文章数", str(args.max_articles) if args.max_articles else "不限"),
        ("输出目录", output_path),
        ("输出结构", "扁平" if args.flat_output else "按分类分层"),
        ("只列链接", "是" if args.list_only else "否"),
        ("断点续传", "是" if args.resume else "否"),
        ("清除旧断点", "是" if args.clear_checkpoint else "否"),
    ]
    if not args.list_only:
        rows.extend(
            [
                ("抓取间隔", f"{args.delay:g}s"),
                ("请求节流", f"{args.request_interval:g}s + {args.request_jitter:g}s jitter"),
                ("浏览器", args.browser),
                ("无头模式", "是" if args.headless else "否"),
                ("覆盖已有文件", "是" if args.overwrite else "否"),
                ("修复已有文件", "是" if args.repair_existing else "否"),
                ("渲染超时", f"{args.timeout}s"),
                ("图片超时", f"{args.image_timeout:g}s"),
                ("验证冷却", format_seconds_brief(args.challenge_cooldown)),
            ]
        )
    return rows


def run_interactive(args: argparse.Namespace) -> bool:
    print("先知社区文章爬虫 - 交互模式")
    print(f"{format_tag('+', ANSI_CYAN)} 正在获取板块页数...")

    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT})
    choices = build_category_choices(session)
    display_category_choices(choices)

    args.section, section_label = prompt_section_choice(choices, args.section or "recommend")

    print_interactive_section("抓取范围")
    args.start_page = prompt_int("起始页", args.start_page, minimum=1)
    args.pages = prompt_int("抓取页数", args.pages, minimum=1)
    args.max_articles = prompt_int("最多文章数，0 表示不限", args.max_articles, minimum=0)

    print_interactive_section("输出设置")
    args.output_dir = prompt_text("输出目录", args.output_dir)
    args.flat_output = prompt_bool("使用扁平输出目录", args.flat_output)
    args.list_only = prompt_bool("只列出文章链接，不下载正文", args.list_only)
    args.resume = prompt_bool("启用断点续传", args.resume)
    args.clear_checkpoint = prompt_bool("开始前清除旧断点", args.clear_checkpoint)

    if not args.list_only:
        print_interactive_section("抓取方式", "正文抓取需要 Selenium 浏览器")
        args.delay = prompt_float("文章抓取间隔秒数", args.delay, minimum=0)
        args.request_interval = prompt_float("请求最小间隔秒数", args.request_interval, minimum=0)
        args.request_jitter = prompt_float("请求随机抖动秒数", args.request_jitter, minimum=0)
        args.browser = prompt_choice("浏览器", ("auto", "edge", "chrome"), args.browser)
        args.headless = prompt_bool("使用无头浏览器", args.headless)
        args.overwrite = prompt_bool("覆盖已存在 Markdown 文件", args.overwrite)
        args.repair_existing = prompt_bool("命中已存在 Markdown 时修复图片链接", args.repair_existing)
        args.timeout = prompt_int("文章渲染超时秒数", args.timeout, minimum=1)
        args.image_timeout = prompt_float("图片下载超时秒数", args.image_timeout, minimum=0.1)
        args.challenge_cooldown = prompt_float("访问验证后建议冷却秒数", args.challenge_cooldown, minimum=60)

    print_interactive_section("执行摘要")
    summary_rows = summarize_interactive_args(args, section_label)
    for line in format_table(("配置", "值"), summary_rows):
        print(line)

    return prompt_bool("开始执行", True)


def ensure_output_dir(output_dir: str) -> Path:
    path = Path(output_dir).expanduser().resolve()
    path.mkdir(parents=True, exist_ok=True)
    return path


def clean_text(value: str) -> str:
    value = value.replace("\xa0", " ")
    value = re.sub(r"[ \t\r\f\v]+", " ", value)
    value = re.sub(r"\n{3,}", "\n\n", value)
    return value.strip()


def sanitize_path_component(name: str, fallback: str, max_length: int = 120) -> str:
    base = clean_text(name)
    base = re.sub(r'[<>:"/\\\\|?*\x00-\x1f]', "_", base).strip(" .")
    base = re.sub(r"_+", "_", base)
    if not base:
        base = fallback
    base = base[:max_length].rstrip(" .") or fallback
    if base.upper() in WINDOWS_RESERVED_NAMES:
        base = f"_{base}"
    return base


def safe_filename(name: str, article_id: str, published_at: str = "") -> str:
    del published_at
    base = sanitize_path_component(name, f"xianzhi_{article_id}")
    return f"{base}.md"


def article_group_dirname(category: str) -> str:
    return sanitize_path_component(category, "未分类", max_length=80)


def article_output_dir(
    summary_or_article: ArticleSummary | ArticleDetail,
    output_dir: Path,
    flat_output: bool,
) -> Path:
    if flat_output:
        return output_dir
    category = clean_text(getattr(summary_or_article, "category", "")) or "未分类"
    return output_dir / article_group_dirname(category)


def safe_assets_dirname(name: str, article_id: str) -> str:
    base = sanitize_path_component(name, f"xianzhi_{article_id}")
    return f"{base}.assets"


def build_article_image_name(article: ArticleDetail, image_url: str, index: int, content_type: str) -> str:
    article_prefix = sanitize_path_component(article.title, f"xianzhi_{article.article_id}", max_length=60)
    original_name = Path(unquote(urlparse(image_url).path)).stem
    base_name = sanitize_path_component(original_name, f"image_{index:03d}", max_length=60)
    extension = guess_image_extension(image_url, content_type)
    return f"{article_prefix}_{index:03d}_{base_name}{extension}"


def image_referer_candidates(image_url: str, article_url: str) -> list[str]:
    host = (urlparse(image_url).hostname or "").lower()
    referers = [article_url]
    if "csdnimg.cn" in host:
        referers.append("https://blog.csdn.net/")
    elif "cnblogs.com" in host:
        referers.append("https://www.cnblogs.com/")
    elif "gitee.com" in host:
        referers.append("https://gitee.com/")
    elif "githubusercontent.com" in host:
        referers.append("https://github.com/")
    referers.append(SITE_ROOT + "/")
    return list(dict.fromkeys(referers))


def is_nonempty_file(path: Path) -> bool:
    try:
        return path.is_file() and path.stat().st_size > 0
    except OSError:
        return False


def article_id_from_url(url: str) -> str:
    match = re.search(r"/news/(\d+)", url)
    return match.group(1) if match else ""


def fetch_article_list(
    session: requests.Session,
    page: int,
    news_type: str,
    category: int = 0,
    cate_id: int = 0,
) -> list[ArticleSummary]:
    response = paced_get(
        session,
        LIST_ENDPOINT,
        params=build_list_params(page, news_type, category, cate_id),
        headers=REQUEST_HEADERS,
        timeout=20,
    )
    force_utf8_response(response)
    response.raise_for_status()
    payload = response.json()
    html_fragment = payload.get("data", "")
    if not html_fragment:
        return []

    soup = BeautifulSoup(html_fragment, "lxml")
    articles: list[ArticleSummary] = []
    seen_ids: set[str] = set()
    for item in soup.select("div.news_item"):
        title_node = item.select_one("a.news_title[href*='/news/']")
        if not title_node:
            continue

        url = urljoin(SITE_ROOT, title_node.get("href", "").strip())
        article_id = article_id_from_url(url)
        if not article_id or article_id in seen_ids:
            continue

        excerpt_node = item.select_one("div.news_word > p")
        category_node = item.select_one(".cates_span")
        meta_node = item.select_one(".news_bm")
        user_spans = item.select(".user-info span")
        meta_text = clean_text(meta_node.get_text(" ", strip=True)) if meta_node else ""
        time_match = re.search(r"\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}", meta_text)
        views_match = re.search(r"(\d+)\s*浏览", meta_text)

        author = clean_text(user_spans[0].get_text(" ", strip=True)) if user_spans else ""
        location = clean_text(user_spans[1].get_text(" ", strip=True)) if len(user_spans) > 1 else ""

        articles.append(
            ArticleSummary(
                article_id=article_id,
                title=clean_text(title_node.get_text(" ", strip=True)),
                url=url,
                excerpt=clean_text(excerpt_node.get_text(" ", strip=True)) if excerpt_node else "",
                author=author,
                location=location,
                published_at=time_match.group(0) if time_match else "",
                views=views_match.group(1) if views_match else "",
                category=clean_text(category_node.get_text(" ", strip=True)) if category_node else "",
            )
        )
        seen_ids.add(article_id)
    return articles


def find_first_existing(paths: Iterable[str]) -> str:
    for value in paths:
        if value and os.path.exists(value):
            return value
    return ""


def node_binary_candidates() -> list[str]:
    which_node = shutil.which("node") or ""
    which_node_exe = shutil.which("node.exe") or ""
    return [
        os.environ.get("NODE_BINARY", ""),
        which_node,
        which_node_exe,
    ]


def edge_binary_candidates() -> list[str]:
    return [
        os.environ.get("EDGE_BINARY", ""),
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        str(Path.home() / "AppData/Local/Microsoft/Edge/Application/msedge.exe"),
    ]


def chrome_binary_candidates() -> list[str]:
    return [
        os.environ.get("CHROME_BINARY", ""),
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        str(Path.home() / "AppData/Local/Google/Chrome/Application/chrome.exe"),
    ]


def apply_browser_profile_options(options, user_data_dir: str, profile_directory: str) -> None:
    user_data_dir = clean_text(user_data_dir)
    profile_directory = clean_text(profile_directory)
    if user_data_dir:
        options.add_argument(f"--user-data-dir={Path(user_data_dir).expanduser()}")
    if profile_directory:
        options.add_argument(f"--profile-directory={profile_directory}")


def build_edge_driver(
    driver_path: str,
    headless: bool,
    user_data_dir: str = "",
    profile_directory: str = "",
) -> webdriver.Edge:
    options = EdgeOptions()
    options.use_chromium = True
    binary = find_first_existing(edge_binary_candidates())
    if binary:
        options.binary_location = binary
    options.add_argument("--disable-gpu")
    options.add_argument("--window-size=1440,2400")
    options.add_argument("--lang=zh-CN")
    options.add_argument(f"--user-agent={USER_AGENT}")
    options.add_argument("--disable-blink-features=AutomationControlled")
    apply_browser_profile_options(options, user_data_dir, profile_directory)
    if headless:
        options.add_argument("--headless=new")
    service = EdgeService(executable_path=driver_path) if driver_path else None
    driver = webdriver.Edge(service=service, options=options) if service else webdriver.Edge(options=options)
    driver.set_page_load_timeout(60)
    return driver


def build_chrome_driver(
    driver_path: str,
    headless: bool,
    user_data_dir: str = "",
    profile_directory: str = "",
) -> webdriver.Chrome:
    options = ChromeOptions()
    binary = find_first_existing(chrome_binary_candidates())
    if binary:
        options.binary_location = binary
    options.add_argument("--disable-gpu")
    options.add_argument("--window-size=1440,2400")
    options.add_argument("--lang=zh-CN")
    options.add_argument(f"--user-agent={USER_AGENT}")
    options.add_argument("--disable-blink-features=AutomationControlled")
    apply_browser_profile_options(options, user_data_dir, profile_directory)
    if headless:
        options.add_argument("--headless=new")
    service = ChromeService(executable_path=driver_path) if driver_path else None
    driver = webdriver.Chrome(service=service, options=options) if service else webdriver.Chrome(options=options)
    driver.set_page_load_timeout(60)
    return driver


def build_driver(
    browser: str,
    driver_path: str,
    headless: bool,
    user_data_dir: str = "",
    profile_directory: str = "",
):
    candidates: list[tuple[str, callable]] = []
    if browser in ("auto", "edge"):
        candidates.append(
            ("edge", lambda: build_edge_driver(driver_path, headless, user_data_dir, profile_directory))
        )
    if browser in ("auto", "chrome"):
        candidates.append(
            ("chrome", lambda: build_chrome_driver(driver_path, headless, user_data_dir, profile_directory))
        )

    errors: list[str] = []
    for name, factory in candidates:
        try:
            driver = factory()
            progress_log(f"{format_tag('+', ANSI_CYAN)} Browser ready: {name}")
            return driver
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{name}: {exc}")

    joined = "\n".join(f"  - {item}" for item in errors) if errors else "  - no browser candidates tried"
    raise RuntimeError(
        "Unable to start Selenium.\n"
        "Check your browser/driver setup, or pass --driver-path explicitly.\n"
        f"{joined}"
    )


def has_challenge_markers(source: str) -> bool:
    return any(marker in source for marker in CHALLENGE_MARKERS)


def wait_for_article_render(driver, timeout: int, allow_manual_challenge: bool = True) -> str:
    def page_ready(current_driver) -> bool:
        source = current_driver.page_source or ""
        if has_challenge_markers(source):
            return False
        return bool(current_driver.find_elements(By.CSS_SELECTOR, "h1, article, main, .ql-editor, [class*='content']"))

    try:
        WebDriverWait(driver, timeout, poll_frequency=1).until(page_ready)
    except Exception:
        source = driver.page_source or ""
        if has_challenge_markers(source):
            if allow_manual_challenge:
                progress_log(
                    f"{format_tag('!', ANSI_YELLOW)} Aliyun verification is open in the browser. "
                    "Finish it there, then press Enter here to continue."
                )
                input()
                WebDriverWait(driver, timeout, poll_frequency=1).until(page_ready)
            else:
                raise ChallengeDetectedError(
                    "Aliyun anti-bot challenge did not finish in time. "
                    "Run without --headless or remove --no-manual-challenge."
                )
        else:
            raise
    source = driver.page_source or ""
    if has_challenge_markers(source):
        raise ChallengeDetectedError(
            "Aliyun anti-bot challenge did not finish in time. Try a slower fetch rate after a cooldown window."
        )
    time.sleep(1.5)
    try:
        driver.execute_script("window.scrollTo(0, document.body.scrollHeight);")
        time.sleep(0.8)
        driver.execute_script("window.scrollTo(0, 0);")
    except Exception:
        pass
    return driver.page_source or ""


def get_meta_content(soup: BeautifulSoup, *meta_keys: tuple[str, str]) -> str:
    for attr_name, attr_value in meta_keys:
        node = soup.find("meta", attrs={attr_name: attr_value})
        if node and node.get("content"):
            return clean_text(node["content"])
    return ""


def extract_author(soup: BeautifulSoup) -> str:
    meta_author = get_meta_content(soup, ("name", "author"), ("property", "article:author"))
    if meta_author:
        return meta_author

    candidates: list[str] = []
    for node in soup.select("a[href*='/users/'], .author, [class*='author'], [class*='user']"):
        text = clean_text(node.get_text(" ", strip=True))
        if 1 <= len(text) <= 60 and "浏览" not in text:
            candidates.append(text)
    return candidates[0] if candidates else ""


def extract_published_at(soup: BeautifulSoup, source_text: str) -> str:
    for node in soup.select("time[datetime]"):
        value = clean_text(node.get("datetime", ""))
        if value:
            return value

    meta_time = get_meta_content(
        soup,
        ("property", "article:published_time"),
        ("name", "publish-date"),
        ("name", "pubdate"),
    )
    if meta_time:
        return meta_time

    match = re.search(r"\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}(?::\d{2})?", source_text)
    return match.group(0) if match else ""


def extract_views(source_text: str) -> str:
    match = re.search(r"(\d+)\s*浏览", source_text)
    return match.group(1) if match else ""


def node_noise_score(node: Tag) -> int:
    attrs = " ".join(node.get("class", [])) + " " + (node.get("id") or "")
    lower = attrs.lower()
    return sum(1 for hint in NOISE_HINTS if hint in lower)


def score_content_candidate(node: Tag) -> int:
    text = clean_text(node.get_text("\n", strip=True))
    if len(text) < 280:
        return -1

    paragraphs = len(node.find_all(["p", "li"]))
    code_blocks = len(node.find_all(["pre", "code"]))
    images = len(node.find_all("img"))
    links = len(node.find_all("a"))
    heading_bonus = len(node.find_all(["h2", "h3", "h4"])) * 25
    noise_penalty = node_noise_score(node) * 300
    return len(text) + paragraphs * 35 + code_blocks * 90 + images * 25 + heading_bonus - links * 4 - noise_penalty


def find_content_node(soup: BeautifulSoup) -> Tag:
    preferred_selectors = [
        "article",
        ".ql-editor",
        ".news_detail_content",
        ".news-content",
        ".detail-content",
        ".article-content",
        ".markdown-body",
        ".content-detail",
        "#content",
        "main",
    ]
    best: Tag | None = None
    best_score = -1

    for selector in preferred_selectors:
        for node in soup.select(selector):
            score = score_content_candidate(node)
            if score > best_score:
                best = node
                best_score = score
        if best_score > 0:
            return best  # Prefer site-specific selectors when they have enough text.

    for node in soup.find_all(["article", "section", "main", "div"]):
        score = score_content_candidate(node)
        if score > best_score:
            best = node
            best_score = score

    if not best:
        raise RuntimeError("Unable to locate article content in the rendered page.")
    return best


def extract_image_src(node: Tag, base_url: str) -> str:
    for attr in ("src", "data-src", "data-original", "data-actualsrc", "data-url", "data-lazy-src"):
        value = clean_text(node.get(attr, ""))
        if value and not value.startswith("data:"):
            return urljoin(base_url, value)

    srcset = clean_text(node.get("srcset", "") or node.get("data-srcset", ""))
    if srcset:
        first = srcset.split(",")[0].strip().split(" ")[0]
        if first and not first.startswith("data:"):
            return urljoin(base_url, first)
    return ""


def render_card_markdown(node: Tag, base_url: str) -> str:
    if node.name != "card":
        return ""

    card_name = clean_text(node.get("name", "")).lower()
    raw_value = clean_text(node.get("value", ""))
    if not raw_value:
        return ""

    payload = raw_value[5:] if raw_value.startswith("data:") else raw_value
    payload = unquote(payload)
    try:
        card_data = json.loads(payload)
    except json.JSONDecodeError:
        return ""

    if card_name == "image":
        src = urljoin(base_url, clean_text(str(card_data.get("src", ""))))
        if not src:
            return ""

        alt = clean_text(str(card_data.get("title") or "")) or "image"
        return f"![{alt}]({src})"

    if card_name == "codeblock":
        code_text = str(card_data.get("code", "")).replace("\r\n", "\n").rstrip("\n")
        if not code_text:
            return ""

        language = clean_text(str(card_data.get("mode") or "")).lower()
        if language in {"plain", "plaintext", "text"}:
            language = ""

        return f"```{language}\n{code_text}\n```"

    return ""


def inline_text(node: Tag | NavigableString, base_url: str) -> str:
    if isinstance(node, NavigableString):
        return clean_text(str(node))
    if not isinstance(node, Tag):
        return ""
    if node.name in {"script", "style", "noscript", "template"}:
        return ""
    if node.name == "br":
        return "\n"
    if node.name == "img":
        src = extract_image_src(node, base_url)
        alt = clean_text(node.get("alt", "")) or "image"
        return f"![{alt}]({src})" if src else ""
    if node.name == "card":
        return render_card_markdown(node, base_url)
    if node.name == "a":
        href = urljoin(base_url, node.get("href", "").strip()) if node.get("href") else ""
        text = clean_text("".join(inline_text(child, base_url) for child in node.children))
        if href:
            return f"[{text or href}]({href})"
        return text
    if node.name in {"strong", "b"}:
        inner = clean_text("".join(inline_text(child, base_url) for child in node.children))
        return f"**{inner}**" if inner else ""
    if node.name in {"em", "i"}:
        inner = clean_text("".join(inline_text(child, base_url) for child in node.children))
        return f"*{inner}*" if inner else ""
    if node.name == "code" and node.parent and node.parent.name != "pre":
        inner = clean_text(node.get_text(" ", strip=True))
        return f"`{inner}`" if inner else ""
    return "".join(inline_text(child, base_url) for child in node.children)


def block_children_markdown(node: Tag, base_url: str) -> str:
    parts: list[str] = []
    for child in node.children:
        parts.append(node_to_markdown(child, base_url))
    return "".join(parts)


def render_table(node: Tag) -> str:
    rows: list[list[str]] = []
    for row in node.select("tr"):
        cells = [clean_text(cell.get_text(" ", strip=True)) for cell in row.find_all(["th", "td"])]
        if cells:
            rows.append(cells)
    if not rows:
        return ""

    width = max(len(row) for row in rows)
    rows = [row + [""] * (width - len(row)) for row in rows]
    header = rows[0]
    separator = ["---"] * width
    body = rows[1:] or [[""] * width]

    lines = [
        "| " + " | ".join(header) + " |",
        "| " + " | ".join(separator) + " |",
    ]
    for row in body:
        lines.append("| " + " | ".join(row) + " |")
    return "\n".join(lines) + "\n\n"


def render_list(node: Tag, base_url: str, ordered: bool, level: int = 0) -> str:
    lines: list[str] = []
    index = 1
    for li in node.find_all("li", recursive=False):
        prefix = f"{index}. " if ordered else "- "
        indent = "  " * level
        inline_parts: list[str] = []
        nested_parts: list[str] = []
        for child in li.children:
            if isinstance(child, Tag) and child.name in {"ul", "ol"}:
                nested_parts.append(render_list(child, base_url, child.name == "ol", level + 1))
            else:
                inline_parts.append(inline_text(child, base_url))
        line_text = clean_text(" ".join(part for part in inline_parts if part))
        if line_text:
            lines.append(f"{indent}{prefix}{line_text}")
        else:
            lines.append(f"{indent}{prefix}".rstrip())
        for nested in nested_parts:
            nested = nested.rstrip()
            if nested:
                lines.append(nested)
        index += 1
    return "\n".join(lines) + "\n\n"


def detect_code_language(node: Tag) -> str:
    classes = " ".join(node.get("class", []))
    match = re.search(r"(?:language|lang)-([a-zA-Z0-9_+-]+)", classes)
    return match.group(1) if match else ""


def node_to_markdown(node: Tag | NavigableString, base_url: str) -> str:
    if isinstance(node, NavigableString):
        return clean_text(str(node))
    if not isinstance(node, Tag):
        return ""
    if node.name in {"script", "style", "noscript", "template"}:
        return ""
    if node.name in {"h1", "h2", "h3", "h4", "h5", "h6"}:
        level = int(node.name[1])
        text = clean_text(node.get_text(" ", strip=True))
        return f"{'#' * level} {text}\n\n" if text else ""
    if node.name == "p":
        text = clean_text(inline_text(node, base_url))
        return f"{text}\n\n" if text else ""
    if node.name == "br":
        return "\n"
    if node.name == "hr":
        return "\n---\n\n"
    if node.name == "img":
        text = inline_text(node, base_url)
        return f"{text}\n\n" if text else ""
    if node.name == "card":
        text = render_card_markdown(node, base_url)
        return f"{text}\n\n" if text else ""
    if node.name == "pre":
        code_node = node.find("code")
        lang = detect_code_language(code_node or node)
        # Preserve original line breaks inside syntax-highlighted spans without
        # inserting extra newlines between every token.
        code_text = (code_node or node).get_text("", strip=False)
        code_text = code_text.rstrip("\n")
        return f"```{lang}\n{code_text}\n```\n\n"
    if node.name == "blockquote":
        inner = compact_markdown(block_children_markdown(node, base_url)).strip()
        if not inner:
            return ""
        quoted = "\n".join(f"> {line}" if line else ">" for line in inner.splitlines())
        return quoted + "\n\n"
    if node.name == "ul":
        return render_list(node, base_url, ordered=False)
    if node.name == "ol":
        return render_list(node, base_url, ordered=True)
    if node.name == "table":
        return render_table(node)
    if node.name in {"article", "main", "section", "div", "figure"}:
        text = block_children_markdown(node, base_url)
        if text.strip():
            return text
        inline = clean_text(inline_text(node, base_url))
        return f"{inline}\n\n" if inline else ""
    if node.name == "figcaption":
        text = clean_text(inline_text(node, base_url))
        return f"*{text}*\n\n" if text else ""
    if node.name == "li":
        return clean_text(inline_text(node, base_url))
    return clean_text(inline_text(node, base_url))


def compact_markdown(markdown: str) -> str:
    markdown = markdown.replace("\r\n", "\n")
    markdown = re.sub(r"[ \t]+\n", "\n", markdown)
    markdown = re.sub(r"\n{3,}", "\n\n", markdown)
    return markdown.strip() + "\n"


def html_to_markdown(node: Tag, base_url: str) -> str:
    return compact_markdown(node_to_markdown(node, base_url))


def guess_image_extension(image_url: str, content_type: str) -> str:
    ext = Path(unquote(urlparse(image_url).path)).suffix.lower()
    if ext in IMAGE_EXTENSIONS:
        return ext

    content_type = content_type.split(";", 1)[0].strip().lower()
    preferred = {
        "image/jpeg": ".jpg",
        "image/png": ".png",
        "image/gif": ".gif",
        "image/webp": ".webp",
        "image/svg+xml": ".svg",
        "image/bmp": ".bmp",
        "image/x-icon": ".ico",
        "image/tiff": ".tiff",
        "image/avif": ".avif",
        "image/apng": ".apng",
    }
    if content_type in preferred:
        return preferred[content_type]

    guessed = mimetypes.guess_extension(content_type) or ""
    if guessed in IMAGE_EXTENSIONS:
        return guessed

    if content_type.startswith("image/"):
        return ".jpg"
    return ext or ".img"


def download_article_image(
    session: requests.Session,
    article: ArticleDetail,
    image_url: str,
    article_url: str,
    target_dir: Path,
    index: int,
    overwrite: bool,
    image_timeout: float,
) -> Path:
    fast_file_name = build_article_image_name(article, image_url, index, "")
    fast_file_path = target_dir / fast_file_name
    if fast_file_path.exists() and not overwrite:
        if is_nonempty_file(fast_file_path):
            return fast_file_path
        try:
            fast_file_path.unlink()
        except OSError:
            pass

    response: requests.Response | None = None
    last_error: Exception | None = None
    for referer in image_referer_candidates(image_url, article_url):
        headers = {
            "User-Agent": USER_AGENT,
            "Accept": IMAGE_ACCEPT,
            "Referer": referer,
        }
        try:
            response = paced_get(session, image_url, headers=headers, stream=True, timeout=image_timeout)
            response.raise_for_status()
            break
        except (requests.Timeout, requests.ConnectionError):
            raise
        except requests.HTTPError as exc:
            last_error = exc
            status_code = exc.response.status_code if exc.response is not None else 0
            if status_code not in {401, 403, 429}:
                raise
        except requests.RequestException as exc:
            last_error = exc
    else:
        if last_error:
            raise last_error
        raise RuntimeError(f"Unable to download image: {image_url}")

    if response is None:
        raise RuntimeError(f"Unable to download image: {image_url}")

    file_name = build_article_image_name(article, image_url, index, response.headers.get("Content-Type", ""))
    file_path = target_dir / file_name

    if file_path.exists() and not overwrite:
        if is_nonempty_file(file_path):
            return file_path
        try:
            file_path.unlink()
        except OSError:
            pass

    with file_path.open("wb") as handle:
        for chunk in response.iter_content(chunk_size=8192):
            if chunk:
                handle.write(chunk)
    return file_path


def localize_markdown_images(
    markdown: str,
    article: ArticleDetail,
    output_dir: Path,
    session: requests.Session,
    overwrite: bool,
    image_timeout: float,
) -> str:
    if "](http" not in markdown and "](<http" not in markdown:
        return markdown
    pic_dir = output_dir / PIC_DIRNAME
    cache: dict[str, Path | None] = {}

    def replace(match: re.Match[str]) -> str:
        raw_url = match.group("url").strip()
        image_url = raw_url[1:-1].strip() if raw_url.startswith("<") and raw_url.endswith(">") else raw_url
        parsed = urlparse(image_url)
        if parsed.scheme not in {"http", "https"}:
            return match.group(0)

        if image_url not in cache:
            pic_dir.mkdir(parents=True, exist_ok=True)
            try:
                cache[image_url] = download_article_image(
                    session=session,
                    article=article,
                    image_url=image_url,
                    article_url=article.url,
                    target_dir=pic_dir,
                    index=len(cache) + 1,
                    overwrite=overwrite,
                    image_timeout=image_timeout,
                )
            except Exception as exc:  # noqa: BLE001
                cache[image_url] = None
                progress_log(
                    f"    {format_tag('fail', ANSI_RED)} image -> "
                    f"{format_target(image_url, 16)} ({exc})"
                )

        local_path = cache[image_url]
        if not local_path:
            return match.group(0)

        relative_path = quote(local_path.relative_to(output_dir).as_posix(), safe="/._-~")
        return f"![{match.group('alt')}]({relative_path})"

    return MARKDOWN_IMAGE_RE.sub(replace, markdown)


def solve_challenge_cookie(html_text: str, url: str) -> str:
    node_binary = find_first_existing(node_binary_candidates())
    if not node_binary:
        raise RuntimeError("Node.js is required to solve the Aliyun challenge cookie automatically.")

    result = subprocess.run(
        [node_binary, "-e", NODE_CHALLENGE_SOLVER, url],
        input=html_text,
        text=True,
        capture_output=True,
        timeout=20,
        check=False,
    )
    cookie = result.stdout.strip()
    if result.returncode != 0 or not cookie:
        error_output = clean_text(result.stderr or result.stdout) or f"exit code {result.returncode}"
        raise ChallengeDetectedError(f"Failed to compute challenge cookie: {error_output}")
    return cookie


def fetch_article_html_via_requests(session: requests.Session, url: str, timeout: int) -> str:
    request_headers = {"User-Agent": USER_AGENT, "Referer": LIST_ENDPOINT}
    host = urlparse(url).hostname or "xz.aliyun.com"

    for _ in range(3):
        response = paced_get(session, url, headers=request_headers, timeout=timeout)
        force_utf8_response(response)
        response.raise_for_status()
        html_text = response.text
        if not any(marker in html_text for marker in CHALLENGE_MARKERS):
            return html_text

        cookie = solve_challenge_cookie(html_text, url)
        session.cookies.set("acw_sc__v2", cookie, domain=host, path="/")
        save_session_cookies(session)

    raise ChallengeDetectedError("Aliyun anti-bot challenge could not be solved after multiple retries.")


def extract_js_object_literal(script_text: str, variable_name: str) -> str:
    match = re.search(rf"\b(?:let|var|const)\s+{re.escape(variable_name)}\s*=", script_text)
    if not match:
        return ""

    start = script_text.find("{", match.end())
    if start == -1:
        return ""

    depth = 0
    in_string = False
    string_quote = ""
    escaped = False
    for index in range(start, len(script_text)):
        char = script_text[index]
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == string_quote:
                in_string = False
            continue

        if char in {'"', "'"}:
            in_string = True
            string_quote = char
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return script_text[start : index + 1]
    return ""


def extract_embedded_news_detail(html_text: str) -> dict:
    soup = BeautifulSoup(html_text, "lxml")
    for script in soup.find_all("script"):
        if script.get("src"):
            continue

        script_text = script.get_text() or ""
        if "newsDetail" not in script_text or '"content"' not in script_text:
            continue

        literal = extract_js_object_literal(script_text, "newsDetail")
        if not literal:
            continue

        try:
            news_detail = json.loads(literal)
        except json.JSONDecodeError:
            continue
        return news_detail
    return {}


def extract_embedded_content_node(html_text: str) -> Tag | None:
    news_detail = extract_embedded_news_detail(html_text)
    if news_detail:
        content_html = news_detail.get("content", "")
        if not content_html:
            return None

        content_soup = BeautifulSoup(content_html, "lxml")
        for bad in content_soup(["script", "style", "noscript", "template", "iframe"]):
            bad.decompose()

        for selector in ("#app", "article", "main", "section", "div"):
            node = content_soup.select_one(selector)
            if node and (clean_text(node.get_text("\n", strip=True)) or node.find("img")):
                return node
    return None


def extract_article_detail(html_text: str, summary: ArticleSummary) -> ArticleDetail:
    soup = BeautifulSoup(html_text, "lxml")
    for bad in soup(["script", "style", "noscript", "template", "iframe"]):
        bad.decompose()

    news_detail = extract_embedded_news_detail(html_text)
    title = clean_text(str(news_detail.get("title") or ""))
    meta_title = (
        clean_text(get_meta_content(soup, ("property", "og:title"), ("name", "title")))
        or clean_text(soup.title.get_text(" ", strip=True)) if soup.title else ""
    )
    detail_title = soup.select_one(".detail_title")
    if not title:
        title = clean_text(detail_title.get_text(" ", strip=True)) if detail_title else ""
    if not title:
        title = meta_title
    if not title:
        title = summary.title

    page_text = clean_text(soup.get_text("\n", strip=True))
    author = extract_author(soup) or summary.author
    published_at = extract_published_at(soup, page_text) or summary.published_at
    views = extract_views(page_text) or summary.views
    content_node = extract_embedded_content_node(html_text) or find_content_node(soup)
    body_markdown = html_to_markdown(content_node, summary.url)

    return ArticleDetail(
        article_id=summary.article_id,
        title=title,
        url=summary.url,
        author=author,
        published_at=published_at,
        category=summary.category,
        views=views,
        excerpt=summary.excerpt,
        body_markdown=body_markdown,
    )


def format_article_markdown(article: ArticleDetail) -> str:
    lines = [f"# {article.title}", ""]
    lines.append("- 来源：先知社区")
    lines.append(f"- 原文：{article.url}")
    if article.author:
        lines.append(f"- 作者：{article.author}")
    if article.published_at:
        lines.append(f"- 发布时间：{article.published_at}")
    if article.category:
        lines.append(f"- 分类：{article.category}")
    if article.views:
        lines.append(f"- 浏览：{article.views}")
    if article.excerpt:
        lines.append(f"- 摘要：{article.excerpt}")
    lines.extend(["", "---", "", article.body_markdown.strip(), ""])
    return "\n".join(lines).strip() + "\n"


def configure_persistence_paths(output_dir: Path) -> None:
    global COOKIE_STORE_FILE, MARKDOWN_URL_INDEX_FILE
    COOKIE_STORE_FILE = output_dir / ".session_cookies.json"
    MARKDOWN_URL_INDEX_FILE = output_dir / ".markdown_url_index.json"


def load_session_cookies(session: requests.Session) -> int:
    if COOKIE_STORE_FILE is None or not COOKIE_STORE_FILE.exists():
        return 0
    try:
        payload = json.loads(COOKIE_STORE_FILE.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return 0

    loaded = 0
    for entry in payload.get("cookies", []):
        name = clean_text(str(entry.get("name", "")))
        if not name:
            continue
        value = str(entry.get("value", ""))
        domain = clean_text(str(entry.get("domain", "")))
        path = clean_text(str(entry.get("path", ""))) or "/"
        secure = bool(entry.get("secure", False))
        expires = entry.get("expires")
        kwargs: dict[str, object] = {"path": path, "secure": secure}
        if domain:
            kwargs["domain"] = domain
        if isinstance(expires, (int, float)) and expires > 0:
            kwargs["expires"] = int(expires)
        session.cookies.set(name, value, **kwargs)
        loaded += 1
    return loaded


def save_session_cookies(session: requests.Session) -> int:
    if COOKIE_STORE_FILE is None:
        return 0

    cookies: list[dict[str, object]] = []
    for cookie in session.cookies:
        entry: dict[str, object] = {
            "name": cookie.name,
            "value": cookie.value,
            "domain": cookie.domain or "",
            "path": cookie.path or "/",
            "secure": bool(cookie.secure),
        }
        if cookie.expires is not None:
            entry["expires"] = int(cookie.expires)
        cookies.append(entry)

    payload = {
        "version": 1,
        "saved_at": int(time.time()),
        "cookies": cookies,
    }
    COOKIE_STORE_FILE.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return len(cookies)


def read_saved_article_url_header(path: Path, max_lines: int = 32) -> str:
    if not is_nonempty_file(path):
        return ""
    try:
        with path.open("r", encoding="utf-8", errors="ignore") as handle:
            header = "".join(line for _, line in zip(range(max_lines), handle))
    except OSError:
        return ""
    match = ORIGINAL_URL_RE.search(header)
    return match.group("url") if match else ""


def load_markdown_url_index_cache() -> dict[Path, tuple[str, int, int]]:
    if MARKDOWN_URL_INDEX_FILE is None or not MARKDOWN_URL_INDEX_FILE.exists():
        return {}
    try:
        payload = json.loads(MARKDOWN_URL_INDEX_FILE.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}

    cache: dict[Path, tuple[str, int, int]] = {}
    for entry in payload.get("entries", []):
        raw_path = clean_text(str(entry.get("path", "")))
        if not raw_path:
            continue
        size = entry.get("size")
        mtime_ns = entry.get("mtime_ns")
        if not isinstance(size, int) or not isinstance(mtime_ns, int):
            continue
        cache[Path(raw_path)] = (clean_text(str(entry.get("url", ""))), size, mtime_ns)
    return cache


def flush_markdown_url_index(force: bool = False) -> int:
    global MARKDOWN_URL_INDEX_DIRTY
    if MARKDOWN_URL_INDEX_FILE is None:
        return 0
    if not force and not MARKDOWN_URL_INDEX_DIRTY:
        return len(MARKDOWN_URL_INDEX)

    entries: list[dict[str, object]] = []
    stale_paths: list[Path] = []
    for path, url in sorted(MARKDOWN_URL_INDEX.items(), key=lambda item: str(item[0]).lower()):
        if not path.exists() or not path.is_file():
            stale_paths.append(path)
            continue
        meta = MARKDOWN_URL_INDEX_META.get(path)
        if meta is None:
            try:
                stat = path.stat()
            except OSError:
                stale_paths.append(path)
                continue
            meta = (stat.st_size, stat.st_mtime_ns)
            MARKDOWN_URL_INDEX_META[path] = meta
        entries.append(
            {
                "path": str(path),
                "url": url,
                "size": meta[0],
                "mtime_ns": meta[1],
            }
        )

    for path in stale_paths:
        MARKDOWN_URL_INDEX.pop(path, None)
        MARKDOWN_URL_INDEX_META.pop(path, None)

    payload = {
        "version": 1,
        "saved_at": int(time.time()),
        "entries": entries,
    }
    MARKDOWN_URL_INDEX_FILE.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    MARKDOWN_URL_INDEX_DIRTY = False
    return len(entries)


def rebuild_markdown_url_index(output_dir: Path) -> tuple[int, int, int]:
    MARKDOWN_URL_INDEX.clear()
    MARKDOWN_URL_INDEX_META.clear()
    if not output_dir.exists():
        flush_markdown_url_index(force=True)
        return 0, 0, 0

    cached = load_markdown_url_index_cache()
    count = 0
    reused = 0
    refreshed = 0
    for path in output_dir.rglob("*.md"):
        if not path.is_file():
            continue
        try:
            stat = path.stat()
        except OSError:
            continue
        cached_entry = cached.get(path)
        if cached_entry and cached_entry[1] == stat.st_size and cached_entry[2] == stat.st_mtime_ns:
            url = cached_entry[0]
            reused += 1
        else:
            url = read_saved_article_url_header(path)
            refreshed += 1
        MARKDOWN_URL_INDEX[path] = url
        MARKDOWN_URL_INDEX_META[path] = (stat.st_size, stat.st_mtime_ns)
        count += 1
    flush_markdown_url_index(force=True)
    return count, reused, refreshed


def remove_markdown_url_index(path: Path) -> None:
    global MARKDOWN_URL_INDEX_DIRTY
    MARKDOWN_URL_INDEX.pop(path, None)
    MARKDOWN_URL_INDEX_META.pop(path, None)
    MARKDOWN_URL_INDEX_DIRTY = True


def set_markdown_url_index(path: Path, article_url: str) -> None:
    global MARKDOWN_URL_INDEX_DIRTY
    MARKDOWN_URL_INDEX[path] = article_url
    try:
        stat = path.stat()
    except OSError:
        MARKDOWN_URL_INDEX_META.pop(path, None)
    else:
        MARKDOWN_URL_INDEX_META[path] = (stat.st_size, stat.st_mtime_ns)
    MARKDOWN_URL_INDEX_DIRTY = True


def markdown_primary_path(
    summary_or_article: ArticleSummary | ArticleDetail,
    output_dir: Path,
    flat_output: bool,
) -> Path:
    filename = safe_filename(
        summary_or_article.title,
        summary_or_article.article_id,
        summary_or_article.published_at,
    )
    return article_output_dir(summary_or_article, output_dir, flat_output) / filename


def markdown_legacy_path(
    summary_or_article: ArticleSummary | ArticleDetail,
    output_dir: Path,
    flat_output: bool,
) -> Path | None:
    if flat_output:
        return None
    filename = safe_filename(
        summary_or_article.title,
        summary_or_article.article_id,
        summary_or_article.published_at,
    )
    legacy_path = output_dir / filename
    primary_path = markdown_primary_path(summary_or_article, output_dir, flat_output)
    if legacy_path == primary_path:
        return None
    return legacy_path


def saved_article_url_from_path(path: Path) -> str:
    if path in MARKDOWN_URL_INDEX:
        return MARKDOWN_URL_INDEX[path]
    url = read_saved_article_url_header(path)
    set_markdown_url_index(path, url)
    return url


def existing_markdown_path(
    summary_or_article: ArticleSummary | ArticleDetail,
    output_dir: Path,
    flat_output: bool,
    article_url: str,
) -> Path | None:
    primary_path = markdown_primary_path(summary_or_article, output_dir, flat_output)
    legacy_path = markdown_legacy_path(summary_or_article, output_dir, flat_output)

    for candidate in (primary_path, legacy_path):
        if candidate and candidate.exists() and saved_article_url_from_path(candidate) == article_url:
            return candidate
    return None


def unique_markdown_path(
    article: ArticleDetail,
    output_dir: Path,
    flat_output: bool,
) -> Path:
    primary_path = markdown_primary_path(article, output_dir, flat_output)
    if not primary_path.exists() or not is_nonempty_file(primary_path):
        return primary_path
    if saved_article_url_from_path(primary_path) == article.url:
        return primary_path

    fallback = primary_path.with_name(safe_filename(f"{article.title}_{article.article_id}", article.article_id, article.published_at))
    if not fallback.exists() or not is_nonempty_file(fallback):
        return fallback
    if saved_article_url_from_path(fallback) == article.url:
        return fallback

    counter = 2
    while True:
        candidate = primary_path.with_name(
            safe_filename(f"{article.title}_{article.article_id}_{counter}", article.article_id, article.published_at)
        )
        if not candidate.exists() or not is_nonempty_file(candidate):
            return candidate
        if saved_article_url_from_path(candidate) == article.url:
            return candidate
        counter += 1


def save_markdown(
    article: ArticleDetail,
    output_dir: Path,
    flat_output: bool,
    overwrite: bool,
    session: requests.Session,
    image_timeout: float,
) -> Path:
    article_dir = article_output_dir(article, output_dir, flat_output)
    article_dir.mkdir(parents=True, exist_ok=True)
    existing_path = existing_markdown_path(article, output_dir, flat_output, article.url)
    if existing_path is not None and not overwrite:
        return existing_path
    path = existing_path if existing_path is not None else unique_markdown_path(article, output_dir, flat_output)
    if path.exists() and not overwrite:
        if is_nonempty_file(path):
            return path
        try:
            path.unlink()
        except OSError:
            pass
        remove_markdown_url_index(path)
    markdown = format_article_markdown(article)
    markdown = localize_markdown_images(markdown, article, path.parent, session, overwrite, image_timeout)
    path.write_text(markdown, encoding="utf-8")
    set_markdown_url_index(path, article.url)
    return path


def article_detail_from_summary(summary: ArticleSummary) -> ArticleDetail:
    return ArticleDetail(
        article_id=summary.article_id,
        title=summary.title,
        url=summary.url,
        author=summary.author,
        published_at=summary.published_at,
        category=summary.category,
        views=summary.views,
        excerpt=summary.excerpt,
        body_markdown="",
    )


def repair_existing_markdown_images(
    path: Path,
    summary: ArticleSummary,
    session: requests.Session,
    image_timeout: float,
) -> None:
    markdown = path.read_text(encoding="utf-8")
    repaired = localize_markdown_images(
        markdown=markdown,
        article=article_detail_from_summary(summary),
        output_dir=path.parent,
        session=session,
        overwrite=False,
        image_timeout=image_timeout,
    )
    if repaired != markdown:
        path.write_text(repaired, encoding="utf-8")
        set_markdown_url_index(path, extract_saved_article_url(repaired))


def extract_saved_article_url(markdown: str) -> str:
    match = ORIGINAL_URL_RE.search(markdown)
    return match.group("url") if match else ""


def extract_saved_heading(markdown: str) -> str:
    for line in markdown.splitlines():
        if line.startswith("# "):
            return clean_text(line[2:])
    return ""


def update_markdown_heading(markdown: str, title: str) -> str:
    lines = markdown.splitlines()
    for index, line in enumerate(lines):
        if line.startswith("# "):
            lines[index] = f"# {title}"
            return "\n".join(lines).rstrip() + "\n"
    return f"# {title}\n\n{markdown.rstrip()}\n"


def unique_repair_target(path: Path, title: str, article_id: str, published_at: str = "") -> Path:
    target = path.with_name(safe_filename(title, article_id, published_at))
    if not target.exists() or target.resolve() == path.resolve():
        return target

    fallback = path.with_name(safe_filename(f"{title}_{article_id}", article_id, published_at))
    if not fallback.exists() or fallback.resolve() == path.resolve():
        return fallback

    counter = 2
    while True:
        candidate = path.with_name(safe_filename(f"{title}_{article_id}_{counter}", article_id, published_at))
        if not candidate.exists() or candidate.resolve() == path.resolve():
            return candidate
        counter += 1

def repair_state_path(output_dir: Path) -> Path:
    return output_dir / ".repair_filenames_state.json"


def crawl_state_path(output_dir: Path) -> Path:
    return output_dir / ".crawl_articles_state.json"


def load_repair_state(state_path: Path, mode: str) -> dict:
    if not state_path.exists():
        return {}
    try:
        state = json.loads(state_path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}
    if clean_text(str(state.get("mode", ""))) != mode:
        return {}
    return state


def save_repair_state(
    state_path: Path,
    mode: str,
    entry_url: str,
    entry_path: Path,
    processed_count: int,
    total_count: int,
) -> None:
    payload = {
        "mode": mode,
        "last_completed_url": entry_url,
        "last_completed_path": str(entry_path),
        "processed_count": processed_count,
        "total_count": total_count,
    }
    state_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def clear_repair_state(state_path: Path) -> None:
    try:
        if state_path.exists():
            state_path.unlink()
    except OSError:
        pass


def crawl_resume_mode(
    news_type: str,
    category: int,
    cate_id: int,
    start_page: int,
    pages: int,
    max_articles: int,
    flat_output: bool,
    overwrite: bool,
    list_only: bool,
    repair_existing: bool,
) -> str:
    payload = {
        "type": news_type,
        "category": int(category),
        "cate_id": int(cate_id),
        "start_page": int(start_page),
        "pages": int(pages),
        "max_articles": int(max_articles),
        "flat_output": bool(flat_output),
        "overwrite": bool(overwrite),
        "list_only": bool(list_only),
        "repair_existing": bool(repair_existing),
    }
    return "crawl:" + json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def save_crawl_state(
    state_path: Path,
    mode: str,
    article_url: str,
    article_path: Path,
    processed_count: int,
    total_count: int,
) -> None:
    payload = {
        "mode": mode,
        "last_completed_url": article_url,
        "last_completed_path": str(article_path),
        "processed_count": processed_count,
        "total_count": total_count,
    }
    state_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def iter_repair_entries(paths: list[Path]) -> list[tuple[str, Path]]:
    entries: list[tuple[str, Path]] = []
    for path in paths:
        try:
            markdown = path.read_text(encoding="utf-8")
            url = extract_saved_article_url(markdown)
        except Exception:  # noqa: BLE001
            url = ""
        entries.append((url, path))

    return sorted(
        entries,
        key=lambda item: (
            0 if item[0] else 1,
            item[0] or "",
            item[1].as_posix().casefold(),
        ),
    )


def repair_markdown_filenames(
    output_dir: Path,
    session: requests.Session,
    args: argparse.Namespace,
) -> int:
    paths = sorted(output_dir.rglob("*.md"))
    if not paths:
        print(f"{format_tag('-', ANSI_RED)} No Markdown files found under {format_target(output_dir, 32)}")
        return 1

    entries = iter_repair_entries(paths)
    mode = "verify_all"
    state_path = repair_state_path(output_dir)
    if args.clear_checkpoint:
        clear_repair_state(state_path)
        print(f"{format_tag('+', ANSI_CYAN)} Cleared checkpoint: {format_target(state_path, 26)}")
    state = load_repair_state(state_path, mode) if args.resume else {}
    resume_url = clean_text(str(state.get("last_completed_url", "")))
    resume_path = clean_text(str(state.get("last_completed_path", "")))
    resume_pending = bool(resume_url or resume_path)
    if resume_pending and args.resume:
        print(f"{format_tag('+', ANSI_CYAN)} Resume enabled from checkpoint: {format_target(state_path, 38)}")
    elif not args.resume:
        print(f"{format_tag('+', ANSI_CYAN)} Resume disabled for this run.")
    if args.repair_allow_detail:
        print(f"{format_tag('+', ANSI_CYAN)} Repair filenames: fetching each Markdown file's original detail page.")
    else:
        print(f"{format_tag('+', ANSI_CYAN)} Repair filenames: local-only mode, using saved headings and URLs.")

    driver = None
    repaired_count = 0
    skipped_count = 0
    failed_count = 0
    challenge_error: ChallengeDetectedError | None = None
    try:
        for index, (entry_url, path) in enumerate(entries, start=1):
            if resume_pending:
                matched = (resume_url and entry_url == resume_url) or (resume_path and str(path) == resume_path)
                if matched:
                    resume_pending = False
                continue
            try:
                markdown = path.read_text(encoding="utf-8")
                url = entry_url or extract_saved_article_url(markdown)
                saved_heading = extract_saved_heading(markdown)
                local_article_id = article_id_from_url(url) or sanitize_path_component(path.stem, "local", max_length=40)
                if not url and not saved_heading:
                    skipped_count += 1
                    prefix = f"[{index}/{len(paths)}] "
                    print(
                        f"{prefix}{format_tag('skip', ANSI_YELLOW)} no original URL or heading -> {path.name}"
                    )
                    save_repair_state(state_path, mode, "", path, index, len(entries))
                    continue
                if args.repair_allow_detail:
                    summary = ArticleSummary(
                        article_id=local_article_id,
                        title=saved_heading or f"xianzhi_{local_article_id}",
                        url=url,
                        excerpt="",
                        author="",
                        location="",
                        published_at="",
                        views="",
                        category="",
                    )
                    html_text, driver = fetch_article_html_with_browser_fallback(
                        session,
                        url,
                        args.timeout,
                        driver,
                        args,
                    )
                    detail = extract_article_detail(html_text, summary)
                    repaired_title = detail.title
                    repaired_article_id = detail.article_id or local_article_id
                    repaired_published_at = detail.published_at
                else:
                    repaired_title = saved_heading or path.stem
                    repaired_article_id = local_article_id
                    repaired_published_at = ""

                target = unique_repair_target(path, repaired_title, repaired_article_id, repaired_published_at)
                updated_markdown = update_markdown_heading(markdown, repaired_title)
                current_url = extract_saved_article_url(updated_markdown if updated_markdown != markdown else markdown) or url

                if updated_markdown != markdown:
                    path.write_text(updated_markdown, encoding="utf-8")
                    set_markdown_url_index(path, current_url)

                if target.resolve() != path.resolve():
                    target.parent.mkdir(parents=True, exist_ok=True)
                    original_name = path.name
                    path.rename(target)
                    remove_markdown_url_index(path)
                    set_markdown_url_index(target, current_url)
                    repaired_count += 1
                    prefix = f"[{index}/{len(paths)}] "
                    print(
                        f"{prefix}{format_tag('rename', ANSI_BLUE)} {original_name} -> {target.name}"
                    )
                    save_repair_state(state_path, mode, url, target, index, len(entries))
                elif updated_markdown != markdown:
                    repaired_count += 1
                    prefix = f"[{index}/{len(paths)}] "
                    print(
                        f"{prefix}{format_tag('fix', ANSI_BLUE)} heading -> {path.name}"
                    )
                    save_repair_state(state_path, mode, url, path, index, len(entries))
                else:
                    skipped_count += 1
                    prefix = f"[{index}/{len(paths)}] "
                    print(
                        f"{prefix}{format_tag('ok', ANSI_GREEN)} -> {path.name}"
                    )
                    save_repair_state(state_path, mode, url, path, index, len(entries))

                if args.delay > 0:
                    time.sleep(args.delay)
            except ChallengeDetectedError as exc:
                challenge_error = exc
                prefix = f"[{index}/{len(paths)}] "
                print(f"{prefix}{format_tag('stop', ANSI_RED)} access verification triggered -> {path.name}")
                break
            except Exception as exc:  # noqa: BLE001
                if is_invalid_browser_session(exc):
                    close_driver(driver)
                    driver = None
                failed_count += 1
                prefix = f"[{index}/{len(paths)}] "
                print(
                    f"{prefix}{format_tag('fail', ANSI_RED)} -> {path.name} ({exc})"
                )
    finally:
        close_driver(driver)

    if challenge_error is None:
        clear_repair_state(state_path)
    else:
        print(
            f"{format_tag('cool', ANSI_YELLOW)} Access verification triggered. "
            f"Checkpoint kept at {format_target(state_path, 34)}. "
            f"Wait about {format_seconds_brief(args.challenge_cooldown)} before retrying."
        )
        return 3
    print(
        f"{format_tag('+', ANSI_CYAN)} Filename repair done. "
        f"repaired={repaired_count} skipped={skipped_count} failed={failed_count}"
    )
    return 0 if repaired_count or skipped_count else 2


def sync_browser_cookies_to_session(driver, session: requests.Session, url: str) -> None:
    host = urlparse(url).hostname or ""
    for cookie in driver.get_cookies():
        name = clean_text(str(cookie.get("name", "")))
        value = str(cookie.get("value", ""))
        if not name:
            continue
        domain = clean_text(str(cookie.get("domain", ""))).lstrip(".") or host
        path = clean_text(str(cookie.get("path", ""))) or "/"
        session.cookies.set(name, value, domain=domain, path=path)
    save_session_cookies(session)


def fetch_rendered_html(
    driver,
    url: str,
    timeout: int,
    session: requests.Session | None = None,
    allow_manual_challenge: bool = True,
) -> str:
    driver.get(url)
    html_text = wait_for_article_render(driver, timeout, allow_manual_challenge)
    if session is not None:
        sync_browser_cookies_to_session(driver, session, url)
    return html_text


def fetch_article_html(
    session: requests.Session,
    url: str,
    timeout: int,
    driver=None,
    allow_manual_challenge: bool = True,
) -> str:
    try:
        return fetch_article_html_via_requests(session, url, timeout)
    except Exception as request_error:  # noqa: BLE001
        if driver is None:
            raise RuntimeError(f"Request-based fetch failed and no browser fallback is available: {request_error}") from request_error
        progress_log(f"    {format_tag('fall', ANSI_YELLOW)} requests -> browser ({request_error})")
        return fetch_rendered_html(driver, url, timeout, session, allow_manual_challenge)


def is_invalid_browser_session(exc: Exception) -> bool:
    if not isinstance(exc, WebDriverException):
        return False
    message = str(exc).lower()
    return any(
        marker in message
        for marker in (
            "invalid session id",
            "no such window",
            "target window already closed",
            "web view not found",
            "disconnected",
        )
    )


def close_driver(driver) -> None:
    if driver is None:
        return
    try:
        driver.quit()
    except WebDriverException:
        pass


def fetch_article_html_with_browser_recovery(
    session: requests.Session,
    url: str,
    timeout: int,
    driver,
    args: argparse.Namespace,
) -> tuple[str, object]:
    try:
        return fetch_article_html(session, url, timeout, driver, args.manual_challenge and not args.headless), driver
    except Exception as exc:
        if driver is not None and is_invalid_browser_session(exc):
            progress_log(f"    {format_tag('retry', ANSI_YELLOW)} browser session expired, restarting")
            close_driver(driver)
            driver = build_driver(
                args.browser,
                args.driver_path,
                args.headless,
                args.browser_user_data_dir,
                args.browser_profile_directory,
            )
            return fetch_article_html(session, url, timeout, driver, args.manual_challenge and not args.headless), driver
        raise


def fetch_article_html_with_browser_fallback(
    session: requests.Session,
    url: str,
    timeout: int,
    driver,
    args: argparse.Namespace,
) -> tuple[str, object]:
    try:
        return fetch_article_html_with_browser_recovery(session, url, timeout, driver, args)
    except Exception:
        if driver is None:
            driver = build_driver(
                args.browser,
                args.driver_path,
                args.headless,
                args.browser_user_data_dir,
                args.browser_profile_directory,
            )
        try:
            return fetch_article_html_with_browser_recovery(session, url, timeout, driver, args)
        except Exception as browser_exc:
            if is_invalid_browser_session(browser_exc):
                close_driver(driver)
                driver = None
            raise


def progress_bar(
    current: int,
    total: int,
    saved_count: int,
    skipped_count: int,
    failed_count: int,
    width: int | None = None,
) -> str:
    if total <= 0:
        total = 1
    ratio = min(max(current / total, 0), 1)
    percent = ratio * 100
    suffix = (
        f" {percent:5.1f}% {current}/{total}"
        f" ok:{saved_count:<3} skip:{skipped_count:<3} fail:{failed_count:<3}"
    )
    if width is None:
        terminal_width = shutil.get_terminal_size(fallback=(100, 20)).columns
        width = max(12, terminal_width // 4)
    filled = int(width * ratio)
    empty = width - filled
    bar = colorize("█" * filled, ANSI_BLUE) + colorize("░" * max(empty, 0), ANSI_GRAY)
    suffix = (
        f" {percent:5.1f}% {current}/{total}"
        f" ok:{colorize(f'{saved_count:<3}', ANSI_GREEN)}"
        f" skip:{colorize(f'{skipped_count:<3}', ANSI_YELLOW)}"
        f" fail:{colorize(f'{failed_count:<3}', ANSI_RED)}"
    )
    return f"{bar}{suffix}"


def clear_progress_line() -> None:
    if PROGRESS_TEXT:
        sys.stdout.write("\r" + " " * display_width(PROGRESS_TEXT) + "\r")
        sys.stdout.flush()


def progress_log(message: str) -> None:
    clear_progress_line()
    print(message)
    if PROGRESS_TEXT:
        sys.stdout.write(PROGRESS_TEXT)
        sys.stdout.flush()


def render_progress(
    current: int,
    total: int,
    saved_count: int,
    skipped_count: int,
    failed_count: int,
) -> None:
    global PROGRESS_TEXT
    PROGRESS_TEXT = progress_bar(current, total, saved_count, skipped_count, failed_count)
    sys.stdout.write("\r" + PROGRESS_TEXT)
    sys.stdout.flush()


def finish_progress() -> None:
    global PROGRESS_TEXT
    if PROGRESS_TEXT:
        sys.stdout.write("\n")
        sys.stdout.flush()
        PROGRESS_TEXT = ""


def main() -> int:
    configure_stdio()
    started_at = time.perf_counter()
    args = parse_args()
    configure_request_pacing(args)
    if args.interactive:
        try:
            should_run = run_interactive(args)
        except KeyboardInterrupt:
            print(f"\n{format_tag('!', ANSI_RED)} Interrupted by user.")
            return 130
        if not should_run:
            print(f"{format_tag('+', ANSI_CYAN)} Cancelled.")
            return 0
        configure_request_pacing(args)

    if args.list_categories:
        session = requests.Session()
        session.headers.update({"User-Agent": USER_AGENT})
        for line in list_category_lines_with_page_counts(session):
            print(line)
        return 0

    if args.repair_filenames:
        output_dir = ensure_output_dir(args.output_dir)
        configure_persistence_paths(output_dir)
        session = requests.Session()
        session.headers.update({"User-Agent": USER_AGENT})
        loaded_cookie_count = load_session_cookies(session)
        if loaded_cookie_count:
            print(f"{format_tag('+', ANSI_CYAN)} Loaded {loaded_cookie_count} cookie(s) from cache.")
        rebuild_markdown_url_index(output_dir)
        try:
            return repair_markdown_filenames(output_dir, session, args)
        finally:
            save_session_cookies(session)
            flush_markdown_url_index()

    try:
        news_type, category, cate_id, section_label = resolve_list_mode(args)
    except ValueError as exc:
        print(f"{format_tag('-', ANSI_RED)} {exc}")
        return 1

    output_dir = ensure_output_dir(args.output_dir)
    configure_persistence_paths(output_dir)
    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT})
    loaded_cookie_count = load_session_cookies(session)
    if loaded_cookie_count:
        print(f"{format_tag('+', ANSI_CYAN)} Loaded {loaded_cookie_count} cookie(s) from cache.")

    articles: list[ArticleSummary] = []
    print(f"{format_tag('+', ANSI_CYAN)} Section: {section_label}")
    print(f"{format_tag('+', ANSI_CYAN)} Output layout: {'flat' if args.flat_output else 'grouped by category'}")
    for page in range(args.start_page, args.start_page + args.pages):
        page_articles = fetch_article_list(
            session=session,
            page=page,
            news_type=news_type,
            category=category,
            cate_id=cate_id,
        )
        print(f"{format_tag('page', ANSI_BLUE)} {page}: {len(page_articles)} article(s)")
        articles.extend(page_articles)
        if args.max_articles and len(articles) >= args.max_articles:
            articles = articles[: args.max_articles]
            break

    if not articles:
        save_session_cookies(session)
        print(f"{format_tag('-', ANSI_RED)} No articles were found.")
        return 1

    print(f"{format_tag('queue', ANSI_CYAN)} {len(articles)} article(s) ready")

    if args.list_only:
        for article in articles:
            print(f"{article.article_id}\t{article.title}\t{article.url}")
        save_session_cookies(session)
        return 0

    index_started_at = time.perf_counter()
    indexed_count, reused_index_count, refreshed_index_count = rebuild_markdown_url_index(output_dir)
    print(
        f"{format_tag('+', ANSI_CYAN)} Local Markdown index: "
        f"{indexed_count} file(s), reused={reused_index_count}, refreshed={refreshed_index_count} "
        f"in {time.perf_counter() - index_started_at:.2f}s"
    )

    crawl_mode = crawl_resume_mode(
        news_type,
        category,
        cate_id,
        args.start_page,
        args.pages,
        args.max_articles,
        args.flat_output,
        args.overwrite,
        args.list_only,
        args.repair_existing,
    )
    state_path = crawl_state_path(output_dir)
    if args.clear_checkpoint:
        clear_repair_state(state_path)
        print(f"{format_tag('+', ANSI_CYAN)} Cleared checkpoint: {format_target(state_path, 26)}")
    state = load_repair_state(state_path, crawl_mode) if args.resume else {}
    resume_url = clean_text(str(state.get("last_completed_url", "")))
    resume_path = clean_text(str(state.get("last_completed_path", "")))
    resume_pending = bool(resume_url or resume_path)
    if resume_pending and args.resume:
        print(f"{format_tag('+', ANSI_CYAN)} Resume enabled from checkpoint: {format_target(state_path, 38)}")
    elif not args.resume:
        print(f"{format_tag('+', ANSI_CYAN)} Resume disabled for this run.")

    driver = None
    saved_count = 0
    skipped_count = 0
    failed_count = 0
    challenge_error: ChallengeDetectedError | None = None
    try:
        for index, summary in enumerate(articles, start=1):
            existing_path = existing_markdown_path(summary, output_dir, args.flat_output, summary.url)
            resume_target = existing_path or markdown_primary_path(summary, output_dir, args.flat_output)
            if resume_pending:
                matched = (resume_url and summary.url == resume_url) or (resume_path and str(resume_target) == resume_path)
                if matched:
                    resume_pending = False
                continue
            if existing_path is not None and not args.overwrite:
                if is_nonempty_file(existing_path):
                    prefix = f"[{index}/{len(articles)}] "
                    progress_log(
                        f"{prefix}{format_tag('check', ANSI_YELLOW)} "
                        f"{format_target(summary.url, display_width(prefix) + 10)}"
                    )
                    if not args.repair_existing:
                        skipped_count += 1
                        progress_log(
                            f"    {format_tag('skip', ANSI_YELLOW)} -> "
                            f"{format_markdown_name(existing_path)}"
                        )
                        save_crawl_state(state_path, crawl_mode, summary.url, existing_path, index, len(articles))
                        render_progress(index, len(articles), saved_count, skipped_count, failed_count)
                        if args.delay > 0:
                            time.sleep(args.delay)
                        continue
                    try:
                        repair_existing_markdown_images(existing_path, summary, session, args.image_timeout)
                        skipped_count += 1
                        progress_log(
                            f"    {format_tag('skip', ANSI_YELLOW)} -> "
                            f"{format_markdown_name(existing_path)}"
                        )
                        save_crawl_state(state_path, crawl_mode, summary.url, existing_path, index, len(articles))
                        render_progress(index, len(articles), saved_count, skipped_count, failed_count)
                        if args.delay > 0:
                            time.sleep(args.delay)
                        continue
                    except Exception as exc:  # noqa: BLE001
                        progress_log(
                            f"    {format_tag('fail', ANSI_RED)} existing check -> "
                            f"{format_markdown_name(existing_path)} ({exc}); refetching"
                        )
                else:
                    try:
                        existing_path.unlink()
                    except OSError:
                        pass
                    remove_markdown_url_index(existing_path)

            prefix = f"[{index}/{len(articles)}] "
            progress_log(
                f"{prefix}{format_tag('fetch', ANSI_BLUE)} "
                f"{format_target(summary.url, display_width(prefix) + 10)}"
            )
            try:
                html_text, driver = fetch_article_html_with_browser_fallback(
                    session,
                    summary.url,
                    args.timeout,
                    driver,
                    args,
                )
                detail = extract_article_detail(html_text, summary)
                saved_path = save_markdown(
                    detail,
                    output_dir,
                    args.flat_output,
                    args.overwrite,
                    session,
                    args.image_timeout,
                )
                saved_count += 1
                progress_log(
                    f"    {format_tag('save', ANSI_GREEN)} -> "
                    f"{format_markdown_name(saved_path)}"
                )
                save_crawl_state(state_path, crawl_mode, summary.url, saved_path, index, len(articles))
            except ChallengeDetectedError as exc:
                challenge_error = exc
                progress_log(
                    f"    {format_tag('stop', ANSI_RED)} access verification triggered -> "
                    f"{summary.article_id or summary.url}"
                )
                break
            except Exception as exc:  # noqa: BLE001
                if is_invalid_browser_session(exc):
                    close_driver(driver)
                    driver = None
                failed_count += 1
                progress_log(
                    f"    {format_tag('fail', ANSI_RED)} -> "
                    f"{format_target(summary.url, 15)} ({exc})"
                )
            render_progress(index, len(articles), saved_count, skipped_count, failed_count)
            if args.delay > 0:
                time.sleep(args.delay)
    finally:
        close_driver(driver)
        save_session_cookies(session)
        flush_markdown_url_index()

    finish_progress()
    if challenge_error is None:
        clear_repair_state(state_path)
    else:
        print(
            f"{format_tag('cool', ANSI_YELLOW)} Access verification triggered. "
            f"Checkpoint kept at {format_target(state_path, 34)}. "
            f"Wait about {format_seconds_brief(args.challenge_cooldown)} before retrying."
        )
        return 3
    elapsed = time.perf_counter() - started_at
    print(
        f"{format_tag('+', ANSI_CYAN)} Done in {elapsed:.1f}s. "
        f"saved={saved_count} skipped={skipped_count} failed={failed_count} "
        f"output={format_target(output_dir, 44)}"
    )
    return 0 if saved_count or skipped_count else 2


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print(f"\n{format_tag('!', ANSI_RED)} Interrupted by user.")
        raise SystemExit(130)
