# 先知社区文章爬虫

将先知社区公开文章抓取并保存为 Markdown，支持按精选文章或板块抓取、图片本地化、断点续跑、已保存文章跳过和文件名修复。

> 使用前请确认你的抓取行为符合目标站点的服务条款、robots 规则和当地法律法规。建议设置合理请求间隔，不要高频访问。

## 功能

- 抓取 `https://xz.aliyun.com/news` 文章列表。
- 通过 `requests` 获取页面，并在必要时用 Selenium 渲染文章详情页。
- 保存 Markdown，并将文章图片下载到本地 `pic` 目录。
- 支持按分类目录保存或平铺保存。
- 支持断点续跑、Cookie 缓存、Markdown URL 索引。
- 支持扫描已保存 Markdown 并修复文件名。

## 环境要求

- Python 3.10 或更高版本。
- Microsoft Edge 或 Google Chrome。
- Selenium 可用的浏览器驱动。
  - Selenium 4 通常可以通过 Selenium Manager 自动处理驱动。
  - 如果自动驱动失败，可以使用 `--driver-path` 指定 `msedgedriver.exe` 或 `chromedriver.exe`。
- Node.js 可选。遇到阿里云访问验证时，脚本会尝试调用 `node` 自动计算验证 Cookie；没有 Node.js 时仍可使用非 headless 浏览器手动完成验证。

## 安装

```powershell
git clone https://github.com/flypigc/xianzhiarticle_spider
cd xianzhiarticle_spider

python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Linux/macOS:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## 使用示例

查看帮助:

```powershell
python .\xianzhi_article_spider.py --help
```

交互式运行:

```powershell
python .\xianzhi_article_spider.py --interactive
```

![交互式运行示例](assets/interactive-demo.jpg)

## 常用参数

| 参数 | 说明 |
| --- | --- |
| `--interactive`, `-i` | 打开交互式命令行向导 |
| `--start-page` | 起始列表页，默认 `1` |
| `--pages` | 抓取页数，默认 `1` |
| `--type` | 列表模式，可选 `recommend` 或 `category` |
| `--section`, `--board` | 板块名称或 ID，例如 `recommend`、`24` |
| `--list-categories` | 打印可用板块并退出 |
| `--max-articles` | 最多抓取文章数，`0` 表示不限制 |
| `--output-dir` | Markdown 输出目录，默认 `xianzhi_md` |
| `--flat-output` | 不按分类分目录，直接保存到输出目录 |
| `--browser` | Selenium 浏览器，可选 `auto`、`edge`、`chrome` |
| `--driver-path` | 显式指定浏览器驱动路径 |
| `--headless` | 使用无头浏览器 |
| `--request-interval` | HTTP 请求最小间隔秒数 |
| `--request-jitter` | 额外随机等待秒数 |
| `--delay` | 每篇文章处理后的等待秒数 |
| `--overwrite` | 覆盖已存在的 Markdown |
| `--no-resume` | 不读取断点 |
| `--clear-checkpoint` | 开始前清理断点 |
