"""
内容策展博客 - 以本地 archive 为真相源的个人博客
"""

import hashlib
import json
import html
import math
import os
import tempfile
import threading
import time
from contextlib import contextmanager
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit
from zoneinfo import ZoneInfo

from flask import Flask, render_template, abort, request, send_file, redirect, url_for
from markupsafe import Markup

import re as _re
from urllib.parse import quote as _urlquote
from library_scopes import (
    ScopeConfigError,
    duplicate_public_archive_ids,
    is_public_completed,
    inspect_archive_directory,
    iter_archive_candidate_directories,
    load_scope_config,
)

try:
    import markdown as _md_lib
except ImportError:
    _md_lib = None


_SAFE_MARKDOWN_TAGS = {
    "blockquote", "br", "code", "dd", "div", "dl", "dt", "em", "h1",
    "h2", "h3", "h4", "h5", "h6", "hr", "li", "ol", "p", "pre",
    "strong", "sub", "sup", "table", "tbody", "td", "tfoot", "th",
    "thead", "tr", "ul",
}
_SAFE_MARKDOWN_VOID_TAGS = {"br", "hr"}


class _SafeMarkdownHtml(HTMLParser):
    """Keep formatting without accepting model/archive HTML or link attributes."""

    def __init__(self, citations=None):
        super().__init__(convert_charrefs=False)
        self.parts = []
        self.open_tags = []
        self.citations = citations if isinstance(citations, dict) else {}

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag in _SAFE_MARKDOWN_TAGS:
            self.parts.append(f"<{tag}>")
            if tag not in _SAFE_MARKDOWN_VOID_TAGS:
                self.open_tags.append(tag)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        tag = tag.lower()
        if self.open_tags and self.open_tags[-1] == tag:
            self.open_tags.pop()
            self.parts.append(f"</{tag}>")

    def handle_data(self, data):
        position = 0
        for match in _re.finditer(r"\[(\d+)\]", data):
            self.parts.append(html.escape(data[position:match.start()], quote=False))
            citation_id = match.group(1)
            source = self.citations.get(citation_id)
            is_external = isinstance(source, dict) and source.get("is_external") is True
            url = _safe_url(
                source.get("url") if isinstance(source, dict) else "",
                external_only=is_external,
            )
            if url:
                attrs = ' target="_blank" rel="noopener noreferrer"' if is_external else ""
                self.parts.append(
                    f'<a class="answer-citation" href="{html.escape(url, quote=True)}"'
                    f'{attrs}>[{citation_id}]</a>'
                )
            else:
                self.parts.append(html.escape(match.group(0), quote=False))
            position = match.end()
        self.parts.append(html.escape(data[position:], quote=False))

    def handle_entityref(self, name):
        self.parts.append(f"&{name};")

    def handle_charref(self, name):
        self.parts.append(f"&#{name};")


def _render_safe_markdown(text, citations=None):
    """Render untrusted Markdown with formatting but no authored links or HTML."""
    source = text if isinstance(text, str) else ""
    # Fix AI-generated double heading markers e.g. "### ### 子标题".
    source = _re.sub(
        r"^(#{1,6}) +#{1,6} +", r"\1 ", source, flags=_re.MULTILINE
    )
    # ``<`` and ``&`` are the raw-HTML boundary. Keep Markdown's blockquote
    # operator ``>`` while still encoding quotes shown inside escaped tags.
    source = html.escape(source, quote=True).replace("&gt;", ">")
    rendered = (
        _md_lib.markdown(source, extensions=["extra"])
        if _md_lib is not None
        else source.replace("\n", "<br>")
    )
    parser = _SafeMarkdownHtml(citations)
    parser.feed(rendered)
    parser.close()
    return Markup("".join(parser.parts))


def _render_markdown(text):
    return _render_safe_markdown(text)


def _render_answer_markdown(text, citations=None):
    """Render model prose and link only server-owned citation markers."""
    return _render_safe_markdown(text, citations)


_ENCODED_PATH_BOUNDARY_RE = _re.compile(
    r"%(?:2f|5c|0[0-9a-f]|1[0-9a-f]|7f)", _re.IGNORECASE
)


def _safe_internal_path(path):
    current = path
    for _ in range(6):
        if (
            "\\" in current
            or any(ord(char) < 32 or 127 <= ord(char) <= 159 for char in current)
            or _ENCODED_PATH_BOUNDARY_RE.search(current)
            or any(segment in {".", ".."} for segment in current.split("/"))
        ):
            return False
        try:
            decoded = unquote(current, errors="strict")
        except (UnicodeDecodeError, UnicodeError, ValueError):
            return False
        if decoded == current:
            return True
        current = decoded
    return False


def _safe_url(value, *, external_only=False):
    """Return an HTTP(S) external URL or a same-site absolute path, never both."""
    if not isinstance(value, str):
        return ""
    value = value.strip()
    if not value or "\\" in value or any(ord(char) < 32 for char in value):
        return ""
    try:
        parsed = urlsplit(value)
    except (TypeError, ValueError, UnicodeError):
        return ""
    if external_only:
        return value if (
            parsed.scheme.lower() in {"http", "https"} and parsed.netloc
        ) else ""
    if parsed.scheme or parsed.netloc:
        return ""
    return value if (
        value.startswith("/")
        and not value.startswith("//")
        and _safe_internal_path(parsed.path)
    ) else ""

def _strip_markdown(text):
    """剥除 Markdown 符号，返回纯文本（用于摘要预览）"""
    if not text:
        return ''
    t = text
    t = _re.sub(r'#{1,6}\s+', '', t)           # 标题
    t = _re.sub(r'\*\*(.+?)\*\*', r'\1', t)    # 粗体
    t = _re.sub(r'\*(.+?)\*', r'\1', t)        # 斜体
    t = _re.sub(r'`{3}[\s\S]*?`{3}', '', t)    # 代码块
    t = _re.sub(r'`(.+?)`', r'\1', t)          # 行内代码
    t = _re.sub(r'^\s*[-*+]\s+', '', t, flags=_re.MULTILINE)  # 无序列表
    t = _re.sub(r'^\s*\d+\.\s+', '', t, flags=_re.MULTILINE)  # 有序列表
    t = _re.sub(r'\[(.+?)\]\(.+?\)', r'\1', t) # 链接
    t = _re.sub(r'^>\s*', '', t, flags=_re.MULTILINE)  # 引用
    t = _re.sub(r'\n{2,}', ' ', t)             # 多行变空格
    t = _re.sub(r'\n', ' ', t)
    return t.strip()

def _quote_anchor(quote):
    """金句锚点 id：归一化文本的短 hash。信号链接与详情页两端用同一 filter
    计算，文本一致即命中；不按 index 定位（金句会被 select-quotes 重排、
    rescore 重建，index 含义会漂移）。任何异常返回空串——锚点是增强功能，
    不能让 today_signal 的导入问题把详情页打成 500。"""
    try:
        import today_signal
        norm = today_signal.quote_text(quote)
        if not norm:
            return ""
        return "q-" + hashlib.sha1(norm.encode("utf-8")).hexdigest()[:8]
    except Exception as e:
        app.logger.warning(f"quote_anchor 降级为空锚点: {e}")
        return ""


def _quote_display(quote):
    """金句展示文本：dict 形态取正文；取不到正文时返回空串，绝不渲染 repr。"""
    try:
        import today_signal
        text = today_signal.quote_text(quote)
    except Exception as e:
        app.logger.warning(f"quote_display 归一化失败: {e}")
        text = ""
    if text:
        return text
    return "" if isinstance(quote, dict) else str(quote or "")

# 优先加载项目根目录的 config/.env（开发环境无需手动设置系统变量）
_env_path = Path(__file__).parent.parent / "config" / ".env"
if _env_path.exists():
    try:
        from dotenv import load_dotenv
        load_dotenv(_env_path)
    except ImportError:
        pass  # dotenv 未安装时跳过，依赖系统环境变量

from config import Config
from product_schema import (
    AI_RATING_DISCLAIMER,
    SCORE_VERDICTS,
    TOPICS,
    normalize_score_verdict,
)
import admin_auth
from daily_issues import (
    DAILY_TEXT_LIMITS,
    DailyIssueCorrupt,
    DailyIssueConflict,
    DailyIssueStore,
    DailyIssueValidationError,
    format_share_text,
    validate_issue_date,
)
import daily_editor
import judgment

try:
    import fcntl
except ImportError:  # pragma: no cover - production and supported dev hosts are Unix
    fcntl = None


_COGNITION_RENDER_LOCK = threading.Lock()

app = Flask(__name__)
app.config.from_object(Config)
app.config.setdefault(
    "COGNITION_CARD_DIR",
    str(Path(app.root_path) / "data" / "cognition-cards"),
)
if app.config["BLOG_ADMIN_PASSWORD"] and app.config["SECRET_KEY"] == "content-curation-blog-2026":
    raise RuntimeError("set a private SECRET_KEY before enabling admin login")
app.jinja_env.filters['markdown'] = _render_markdown
app.jinja_env.filters['answer_markdown'] = _render_answer_markdown
app.jinja_env.globals['score_verdict_label'] = normalize_score_verdict
app.jinja_env.globals['ai_rating_disclaimer'] = AI_RATING_DISCLAIMER
app.jinja_env.filters['strip_md'] = _strip_markdown


@app.context_processor
def admin_template_context():
    return {
        "is_admin": admin_auth.is_admin(),
        "admin_csrf_token": admin_auth.csrf_token() if admin_auth.is_admin() else "",
    }


_CONTENT_SECURITY_POLICY = "; ".join((
    "default-src 'self'",
    "img-src 'self' data: https:",
    "media-src 'self' https:",
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com",
    "font-src 'self' data: https://fonts.gstatic.com",
    "script-src 'self' 'unsafe-inline'",
    "connect-src 'self' https://fonts.googleapis.com https://fonts.gstatic.com",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
    "object-src 'none'",
))


def _request_uses_https():
    """Accept HTTPS directly or from the loopback reverse proxy only."""
    if request.is_secure:
        return True
    if request.remote_addr not in {"127.0.0.1", "::1"}:
        return False
    forwarded_proto = request.headers.get("X-Forwarded-Proto", "").split(",", 1)[0]
    return forwarded_proto.strip().lower() == "https"


@app.after_request
def apply_response_policy(response):
    response.headers["Content-Security-Policy"] = _CONTENT_SECURITY_POLICY
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["X-Frame-Options"] = "DENY"
    if _request_uses_https():
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    if (
        request.path.startswith(("/admin/", "/ingest", "/signal/attention"))
        or (admin_auth.is_admin() and response.mimetype == "text/html")
    ):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        admin_auth.validate_csrf()
        if not admin_auth.login_admin(request.form.get("password", "")):
            return render_template("admin_login.html", error="密码不正确", csrf_token=admin_auth.csrf_token()), 401
        return redirect(url_for("index"))
    return render_template("admin_login.html", error="", csrf_token=admin_auth.csrf_token())


@app.post("/admin/logout")
@admin_auth.admin_required
def admin_logout():
    admin_auth.logout_admin()
    return redirect(url_for("index"))


def _article_attribution(article):
    """金句卡署名（guest_info→guests→uploader 降级链），供模板拼「复制文字版」。"""
    try:
        import text_card
        name, role = text_card.resolve_attribution({
            "guest_info": article.get("guest_info"),
            "guests": article.get("guests"),
            "uploader": article.get("creator"),
        })
        return f"{name} · {role}" if role else name
    except Exception:
        return str(article.get("creator") or "")


app.jinja_env.filters['quote_anchor'] = _quote_anchor
app.jinja_env.filters['quote_display'] = _quote_display
app.jinja_env.filters['attribution'] = _article_attribution


# ── 本地 archive 作为真相源（不依赖飞书）─────────────────────────────────────
_PLATFORM_LABELS = {"youtube": "YouTube", "bilibili": "Bilibili",
                    "xiaoyuzhou": "小宇宙", "audio": "音频"}
_ARCHIVE_RFC3339_RE = _re.compile(
    r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:[Zz]|[+-]\d{2}:\d{2})"
)
_archive_cache = {"records": [], "expiry": 0}


def _archive_text(value):
    return value.strip() if isinstance(value, str) else ""


def _archive_date(value):
    if not isinstance(value, str) or not _re.fullmatch(r"[0-9]{8}", value):
        return ""
    try:
        return datetime.strptime(value, "%Y%m%d").date().isoformat()
    except ValueError:
        return ""


def _archive_datetime(value):
    """Format one explicit ISO datetime without borrowing from other fields."""
    value = _archive_text(value)
    if not _ARCHIVE_RFC3339_RE.fullmatch(value):
        return ""
    normalized = value[:-1] + "+00:00" if value.endswith(("Z", "z")) else value
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError:
        return ""
    rendered = parsed.replace(tzinfo=None).isoformat(sep=" ", timespec="minutes")
    if parsed.utcoffset() is None:
        return rendered
    offset = parsed.strftime("%z")
    if offset == "+0000":
        return rendered + " UTC"
    return f"{rendered} {offset[:3]}:{offset[3:]}"


def _archive_number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value if math.isfinite(value) else None


def load_archive_records():
    """直接从本地 archive/*/metadata.json 读取记录，作为博客真相源。
    metadata 已含全部展示字段（标题/评分/金句/嘉宾等），无需再 enrich。"""
    now = time.time()
    if _archive_cache["records"] and now < _archive_cache["expiry"]:
        return _archive_cache["records"]
    records = []
    root = Path(__file__).parent.parent / "archive"
    if root.exists():
        # 目录名以 upload_date 开头，倒序 = 最新在前
        entries = tuple(
            inspect_archive_directory(directory)
            for directory in iter_archive_candidate_directories(root, reverse=True)
        )
        for entry in entries:
            if entry.issue is not None:
                app.logger.warning(
                    "archive metadata skipped directory=%r reason=%s exception_type=%s",
                    entry.directory.name,
                    entry.issue.code,
                    entry.issue.exception_type or "-",
                )
        duplicate_locations = duplicate_public_archive_ids(entries)
        for record_id, directory_names in duplicate_locations.items():
            app.logger.warning(
                "archive records skipped reason=archive_duplicate_id "
                "record_id=%r directories=%r",
                record_id,
                directory_names,
            )
        duplicate_ids = frozenset(duplicate_locations)

        for entry in entries:
            if entry.issue is not None:
                continue
            m = entry.metadata
            record_id = entry.record_id
            if not is_public_completed(m) or record_id in duplicate_ids:
                continue
            d = entry.directory
            pub = _archive_date(m.get("upload_date"))
            dur = _archive_number(m.get("duration")) or 0
            cover = next((c.name for c in sorted(d.glob("cover.*"))), "")
            raw_guests = m.get("guests")
            if isinstance(raw_guests, list):
                guests = "、".join(
                    value.strip() for value in raw_guests
                    if isinstance(value, str) and value.strip()
                )
            else:
                guests = _archive_text(raw_guests)
            platform = _archive_text(m.get("platform"))
            original_title = _archive_text(m.get("title"))
            chinese_title = _archive_text(m.get("chinese_title"))
            summary = _archive_text(m.get("deep_summary"))
            records.append({
                "id": record_id,
                "title": chinese_title or original_title,
                "original_title": original_title,
                "platform": _PLATFORM_LABELS.get(platform, platform),
                "creator": _archive_text(m.get("uploader")),
                "pub_date": pub,
                "processed_at": _archive_datetime(m.get("processed_at")),
                "rewritten_at": _archive_datetime(m.get("rewritten_at")),
                "transcript_available": m.get("transcript_available") is True,
                "link": _archive_text(m.get("url")),
                "duration": round(dur / 60) if dur else 0,
                "guests": guests,
                "summary": summary,
                "cover_url": f"/cover-local/{_urlquote(d.name)}" if cover else "",
                "topic": _archive_text(m.get("topic")),
                "score_total": _archive_number(m.get("score_total")),
                "score_verdict": _archive_text(m.get("score_verdict")),
                "scores": m.get("scores") if isinstance(m.get("scores"), dict) else {},
                "key_quotes": m.get("key_quotes") if isinstance(m.get("key_quotes"), list) else [],
                "core_ideas": m.get("core_ideas") if isinstance(m.get("core_ideas"), list) else [],
                "key_insights": _archive_text(m.get("key_insights")),
                "summary_md": summary,
                "why_watch": _archive_text(m.get("why_watch")),
                "guest_info": m.get("guest_info") if isinstance(m.get("guest_info"), list) else [],
            })
    _archive_cache["records"] = records
    _archive_cache["expiry"] = now + 30  # 30s 轻缓存，新抓内容很快可见
    return records


# ── 路由 ──────────────────────────────────────────────────────────────────
def _issue_store():
    return DailyIssueStore(
        Path(app.config["DAILY_ISSUES_DIR"]),
        app.config["BLOG_TIMEZONE"],
        topic_overrides=_topic_overrides(),
    )


_HOMEPAGE_LIBRARY_THEMES = (
    {
        "slug": "security",
        "title": "AI 安全治理",
        "image": "home-library-security.png",
        "keywords": ("安全", "风险", "治理", "攻击", "评估"),
        "description": "安全作为能力的边界条件，决定了可被允许的未来形态。",
    },
    {
        "slug": "agency",
        "title": "智能体自主性",
        "image": "home-library-agency.png",
        "keywords": ("智能体", "agent", "自主", "代理"),
        "description": "自主性不是走得更快，而是更长远的责任分配设计。",
    },
    {
        "slug": "trust",
        "title": "技术与社会信任",
        "image": "home-library-trust.png",
        "keywords": ("信任", "透明", "问责", "社会"),
        "description": "信任的建立，来自持续、可验证的透明度。",
    },
    {
        "slug": "growth",
        "title": "个人成长与认知",
        "image": "home-library-growth.png",
        "keywords": ("成长", "认知", "学习", "决策"),
        "description": "认知资产的复利，源自持续记录与结构化连接。",
    },
)


def _homepage_library_themes(records):
    """把本地内容库投影到四个长期主题；只报真实命中数。"""
    result = []
    for theme in _HOMEPAGE_LIBRARY_THEMES:
        count = 0
        for record in records:
            corpus = " ".join(str(record.get(field) or "") for field in (
                "title", "original_title", "summary", "topic", "key_insights", "why_watch"
            )).lower()
            if any(keyword.lower() in corpus for keyword in theme["keywords"]):
                count += 1
        result.append({key: value for key, value in theme.items() if key != "keywords"} | {"count": count})
    return result


def _homepage_archive_entries(issues):
    """优先用往期首要判断；历史不足时用本期次要判断补足版面。"""
    entries = []
    for issue in issues[1:4]:
        topics = issue.get("topics") or []
        if not topics:
            continue
        lead = topics[0]
        entries.append({
            "date": issue.get("issue_date", ""),
            "judgment": lead.get("why_ranked") or lead.get("what_happened") or lead.get("title", ""),
            "label": lead.get("category") or "今日判断",
            "url": f"/daily/{issue.get('issue_date', '')}",
        })
    if issues and len(entries) < 3:
        current = issues[0]
        for topic in (current.get("topics") or [])[1:]:
            entries.append({
                "date": current.get("issue_date", ""),
                "judgment": topic.get("why_ranked") or topic.get("what_happened") or topic.get("title", ""),
                "label": topic.get("category") or "今日判断",
                "url": f"/daily/{current.get('issue_date', '')}#topic-{topic.get('topic_id', '')}",
            })
            if len(entries) == 3:
                break
    return entries[:3]


def _local_now():
    return datetime.now(ZoneInfo(app.config["BLOG_TIMEZONE"]))


def _topic_overrides():
    path = app.config.get("TOPIC_OVERRIDES_PATH") or (
        Path(__file__).parent.parent / "config" / "topic-overrides.json"
    )
    return judgment.load_topic_overrides(path)


def _stable_issue_url(issue_date):
    base = str(app.config.get("PUBLIC_BASE_URL") or "").rstrip("/")
    if base:
        return f"{base}/daily/{issue_date}"
    return url_for("daily_issue", issue_date=issue_date, _external=True)


def _issue_view(issue, *, is_home, daily_error=""):
    today = _local_now().date().isoformat()
    issue_date = issue.get("issue_date") if issue else ""
    canonical = _stable_issue_url(issue_date) if issue_date else ""
    admin = admin_auth.is_admin()
    admin_action = "publish" if is_home and issue_date != today else ("revise" if issue else "publish")
    admin_target_date = issue_date if admin_action == "revise" else today
    public_base = str(app.config.get("PUBLIC_BASE_URL") or request.url_root).rstrip("/")
    cognition_path = ""
    if issue_date:
        import xhs_card
        cognition_path = url_for(
            "cognition_card",
            issue_date=issue_date,
            v=xhs_card.cognition_card_digest(issue),
        )
    cognition_public = f"{public_base}{cognition_path}" if cognition_path else ""
    draft_available = True
    draft_message = ""
    if admin:
        try:
            if admin_action == "revise":
                _issue_store().assert_revisable(admin_target_date)
            else:
                _issue_store().next_issue_number()
                import today_signal
                daily_editor.trusted_draft(
                    today_signal.read_signal_cache() or {}, expected_date=today
                )
        except (DailyIssueCorrupt, DailyIssueConflict, ValueError) as exc:
            draft_available = False
            draft_message = str(exc)
    issue_view = judgment.prepare_issue(
        issue, _issue_store().list_issues(), overrides=_topic_overrides()
    ) if issue else None
    return {
        "issue": issue_view,
        "daily_error": daily_error,
        "is_home": is_home,
        "is_current_day": issue_date == today,
        "canonical_url": canonical,
        "cognition_card_url": cognition_public,
        "og_image_url": cognition_public or f"{public_base}/static/og-daily.png",
        "share_text": format_share_text(issue, canonical) if issue else "",
        "is_admin": admin,
        "admin_action": admin_action,
        "admin_target_date": admin_target_date,
        "current_issue_date": today,
        "current_revision": issue.get("revision") if issue and admin_action == "revise" else None,
        "csrf_token": admin_auth.csrf_token() if admin else "",
        "draft_available": draft_available,
        "draft_message": draft_message,
        "editor_limits": DAILY_TEXT_LIMITS if admin else {},
    }


def _trusted_editor_draft(issue_date, *, today, store):
    import today_signal
    published = store.get(issue_date)
    if published:
        published = store.assert_revisable(issue_date)
        current = None
        if issue_date == today:
            try:
                current = daily_editor.trusted_draft(
                    today_signal.read_signal_cache() or {}, expected_date=today
                )
            except ValueError:
                pass
        return daily_editor.revision_draft(published, current), published
    if issue_date != today:
        return None, None
    return daily_editor.trusted_draft(
        today_signal.read_signal_cache() or {}, expected_date=today
    ), None


def _selected_attention(draft, selected_topics):
    selected_ids = {str(row.get("topic_id") or "") for row in selected_topics}
    result, seen = [], set()
    for row in draft.get("attention") or []:
        topic_id = str(row.get("topic_id") or "")
        if not topic_id or topic_id in selected_ids or topic_id in seen or len(result) >= 3:
            continue
        item = dict(row)
        item["attention_status"] = item.get("attention_status") or "watch"
        result.append(item)
        seen.add(topic_id)
    return result


@app.get("/admin/daily/draft")
@admin_auth.admin_required
def admin_daily_draft():
    today = _local_now().date().isoformat()
    issue_date = request.args.get("date") or today
    try:
        validate_issue_date(issue_date)
        store = _issue_store()
        draft, published = _trusted_editor_draft(issue_date, today=today, store=store)
        if draft is None:
            return {"status": "not_found"}, 404
        issue_number = published["issue_number"] if published else store.next_issue_number()
    except DailyIssueValidationError as exc:
        return {"status": "bad_date", "message": str(exc)}, 400
    except DailyIssueCorrupt as exc:
        return {"status": "storage_corrupt", "code": "storage_corrupt", "message": str(exc)}, 503
    except ValueError as exc:
        return {"status": "unavailable", "message": str(exc)}, 409
    return {"status": "ok", "draft": draft, "published": published,
            "issue_meta": {"issue_date": issue_date, "issue_number": issue_number,
                           "revision": published["revision"] if published else 0,
                           "generated_at": draft.get("generated_at") or ""}}


def _editor_request(issue_date, action):
    today = _local_now().date().isoformat()
    body = request.get_json(silent=True)
    if body is None:
        body = {}
    if not isinstance(body, dict):
        return {"status": "bad_request", "message": "JSON 请求体必须为对象"}, 400
    try:
        validate_issue_date(issue_date)
        if action == "publish" and issue_date != today:
            return {"status": "unavailable", "message": "首次发布仅限当日"}, 409
        store = _issue_store()
        try:
            draft, published = _trusted_editor_draft(issue_date, today=today, store=store)
        except ValueError as exc:
            return {"status": "unavailable", "message": str(exc)}, 409
        if action == "publish" and published:
            return {"status": "conflict", "code": "already_published"}, 409
        if action in {"preview", "revise"} and issue_date != today and not published:
            return {"status": "not_found"}, 404
        if draft is None:
            return {"status": "unavailable"}, 409
        if action == "publish" and draft.get("priority_omissions"):
            try:
                daily_editor.validate_first_publish_priority(draft, [])
            except ValueError as exc:
                return {
                    "status": "unavailable",
                    "code": "priority_gate",
                    "message": str(exc),
                }, 409
        selected = daily_editor.apply_selection(draft, body.get("topics"))
        if action == "publish":
            try:
                daily_editor.validate_first_publish_priority(draft, selected)
            except ValueError as exc:
                return {
                    "status": "unavailable",
                    "code": "priority_gate",
                    "message": str(exc),
                }, 409
        attention = _selected_attention(draft, selected)

        # 期刊级字段：请求缺键=继承（已发布沿用现值；首发主线取草稿、手记为空），
        # 显式传空字符串=清除。手记只来自人工输入，机器路径永不写。
        def _issue_field(field):
            value = body.get(field)
            if value is None:
                if published:
                    return str(published.get(field) or "")
                return str(draft.get(field) or "") if field == "main_line" else ""
            if not isinstance(value, str):
                raise DailyIssueValidationError(f"{field} 必须为文本")
            return value

        main_line = _issue_field("main_line")
        editor_note = _issue_field("editor_note")
        if action == "preview":
            surface = body.get("preview_surface")
            if surface not in {"home", "dated"}:
                return {"status": "bad_request", "message": "preview_surface 无效"}, 400
            issue = store.preview(issue_date, selected, attention, now=_local_now(),
                                  main_line=main_line, editor_note=editor_note)
            rendered = render_template("_daily_brief.html", issue=issue, daily_error="",
                                       is_home=surface == "home", is_current_day=issue_date == today)
            return {"status": "ok", "html": rendered}
        if action == "publish":
            issue = store.publish(issue_date, selected, attention, now=_local_now(),
                                  main_line=main_line, editor_note=editor_note)
            status_code, event_kind = 201, "publish"
        else:
            expected = body.get("expected_revision")
            if isinstance(expected, bool) or not isinstance(expected, int):
                return {"status": "bad_request", "message": "expected_revision 必须为整数"}, 400
            issue = store.revise(issue_date, selected, attention,
                                 expected_revision=expected, now=_local_now(),
                                 main_line=main_line, editor_note=editor_note)
            status_code, event_kind = 200, "revise"
        audit_status = "ok"
        try:
            daily_editor.append_editor_event(Path(app.config["DAILY_EDITOR_LOG"]), {
                "kind": event_kind, "issue_date": issue_date, "revision": issue["revision"],
                "draft_topic_ids": [str(row.get("topic_id") or "") for group in ("topics", "candidates", "attention") for row in draft.get(group) or []],
                "published_topic_ids": [row["topic_id"] for row in selected],
            }, now=_local_now())
        except Exception:
            audit_status = "failed"
            app.logger.exception("daily issue committed but editor audit append failed")
        return {"status": "ok", "issue": issue,
                "redirect_url": _stable_issue_url(issue_date),
                "audit_status": audit_status}, status_code
    except DailyIssueCorrupt:
        return {"status": "storage_corrupt", "code": "storage_corrupt"}, 503
    except DailyIssueConflict:
        code = "already_published" if action == "publish" else "revision_conflict"
        return {"status": "conflict", "code": code}, 409
    except (DailyIssueValidationError, ValueError) as exc:
        return {"status": "bad_request", "message": str(exc)}, 400
    except Exception:
        app.logger.exception("daily editor persistence failed")
        return {"status": "error"}, 500


@app.post("/admin/daily/<issue_date>/preview")
@admin_auth.admin_required
def admin_daily_preview(issue_date):
    return _editor_request(issue_date, "preview")


@app.post("/admin/daily/<issue_date>/publish")
@admin_auth.admin_required
def admin_daily_publish(issue_date):
    return _editor_request(issue_date, "publish")


@app.post("/admin/daily/<issue_date>/revise")
@admin_auth.admin_required
def admin_daily_revise(issue_date):
    return _editor_request(issue_date, "revise")


@app.route("/")
def index():
    # 首页是一张由真实简报与真实内容库组成的数字报纸。
    store = _issue_store()
    issues = store.list_issues()
    issue = issues[0] if issues else None
    unrecoverable = store.unrecoverable_dates()
    daily_error = ""
    if unrecoverable and (not issue or max(unrecoverable) >= issue["issue_date"]):
        issue = None
        daily_error = "最新一期暂时无法读取，请稍后再试。"
    records = load_archive_records()
    return render_template("index.html", library_count=len(records),
                           archive_entries=_homepage_archive_entries(issues),
                           library_themes=_homepage_library_themes(records),
                           **_issue_view(issue, is_home=True, daily_error=daily_error))


@app.route("/library")
def library():
    requested_scope = request.args.get("scope", "ai_core")
    if requested_scope not in {"ai_core", "cross_domain"}:
        app.logger.warning("invalid library display scope=%r; using ai_core", requested_scope)
        requested_scope = "ai_core"

    records = load_archive_records()
    try:
        scope_config = load_scope_config(app.config["LIBRARY_SCOPES_PATH"])
        scope_by_id = scope_config.by_id
    except ScopeConfigError as error:
        # A bad display configuration must never turn into an unscoped public
        # library. Keep the page available, but show no potentially misplaced
        # records until the explicit mapping is repaired.
        app.logger.error("library scope configuration is invalid: %s", error)
        scope_by_id = {}

    scoped_records = []
    scope_counts = {"ai_core": 0, "cross_domain": 0}
    for record in records:
        record_id = record.get("id")
        record_scope = scope_by_id.get(record_id) if isinstance(record_id, str) else None
        if record_scope is None:
            app.logger.warning("library record has no display scope id=%r", record_id)
            continue
        scope_counts[record_scope] += 1
        if record_scope == requested_scope:
            scoped_records.append(record)

    records = scoped_records
    # 只保留实际有内容的话题（带数量），按出现频次优先展示，方便顶部筛选栏先露出高频标签。
    raw_topic_counts = {t: sum(1 for r in records if r.get("topic") == t) for t in TOPICS}
    used_topics = sorted(
        [t for t in TOPICS if raw_topic_counts.get(t, 0) > 0],
        key=lambda t: (-raw_topic_counts.get(t, 0), TOPICS.index(t))
    )
    topic_counts = {t: raw_topic_counts[t] for t in used_topics}
    # AI 初评（顺序和合法集合统一来自 product_schema.json）
    _vc = {}
    for r in records:
        v = normalize_score_verdict(r.get("score_verdict"))
        if v:
            _vc[v] = _vc.get(v, 0) + 1
    verdicts = [{"name": v, "count": _vc[v]} for v in SCORE_VERDICTS if v in _vc]
    return render_template("library.html", records=records, topics=used_topics,
                           topic_counts=topic_counts, verdicts=verdicts,
                           library_scope=requested_scope, scope_counts=scope_counts)


@app.get("/daily")
def daily_archive():
    return render_template("daily_archive.html", issues=_issue_store().list_issues())


@app.get("/daily/<issue_date>")
def daily_issue(issue_date):
    try:
        validate_issue_date(issue_date)
    except (ValueError, DailyIssueValidationError):
        abort(404)
    try:
        issue = _issue_store().get(issue_date)
    except DailyIssueCorrupt:
        app.logger.exception("daily issue snapshot is corrupt")
        return render_template("daily_unavailable.html", issue_date=issue_date), 503
    if not issue:
        abort(404)
    return render_template("daily.html", **_issue_view(issue, is_home=False))


@app.get("/daily/<issue_date>/cognition-card.png")
def cognition_card(issue_date):
    """公开只读认知剪报；内容修订后自动换缓存键与 ETag。"""
    try:
        validate_issue_date(issue_date)
    except (ValueError, DailyIssueValidationError):
        abort(404)
    try:
        issue = _issue_store().get(issue_date)
    except DailyIssueCorrupt:
        app.logger.exception("cognition card source issue is corrupt")
        abort(503, description="剪报暂时无法生成")
    if not issue:
        abort(404)

    import xhs_card
    digest = xhs_card.cognition_card_digest(issue)
    output_dir = Path(app.config["COGNITION_CARD_DIR"])
    output = output_dir / f"{issue_date}-{digest}.png"
    if not _valid_png(output):
        output_dir.mkdir(parents=True, exist_ok=True)
        with _cognition_card_generation_lock(output_dir, digest):
            if not _valid_png(output):
                output.unlink(missing_ok=True)
                illustration = Path(app.static_folder) / "img" / "cognition-lock-path-sprout.png"
                if not illustration.is_file():
                    app.logger.error("cognition card illustration is missing")
                    abort(503, description="剪报暂时无法生成")
                fd, temp_name = tempfile.mkstemp(
                    prefix=f".{issue_date}-{digest}-",
                    suffix=".tmp.png",
                    dir=output_dir,
                )
                os.close(fd)
                temp_output = Path(temp_name)
                temp_output.unlink(missing_ok=True)
                try:
                    try:
                        ok, error = xhs_card.render_cognition_card(
                            issue,
                            temp_output,
                            illustration.resolve().as_uri(),
                        )
                    except Exception:
                        app.logger.exception("cognition card renderer raised")
                        abort(503, description="剪报暂时无法生成")
                    if not ok or not _valid_png(temp_output):
                        app.logger.error(
                            "cognition card render failed: %s",
                            error or "invalid PNG output",
                        )
                        abort(503, description="剪报暂时无法生成")
                    os.replace(temp_output, output)
                finally:
                    temp_output.unlink(missing_ok=True)
                    temp_output.with_suffix(".html").unlink(missing_ok=True)
    return send_file(
        output,
        mimetype="image/png",
        etag=digest,
        max_age=86400,
    )


def _valid_png(path):
    """Reject partial/crash-left cache files before serving them."""
    path = Path(path)
    try:
        if path.stat().st_size < 32:
            return False
        with path.open("rb") as handle:
            head = handle.read(8)
            handle.seek(-12, os.SEEK_END)
            tail = handle.read(12)
        return head == b"\x89PNG\r\n\x1a\n" and tail == b"\x00\x00\x00\x00IEND\xaeB`\x82"
    except (OSError, ValueError):
        return False


@contextmanager
def _cognition_card_generation_lock(output_dir, digest):
    """Serialize first render in-process and across WSGI workers."""
    lock_path = Path(output_dir) / f".{digest}.lock"
    with _COGNITION_RENDER_LOCK:
        with lock_path.open("a+", encoding="utf-8") as lock_handle:
            if fcntl is not None:
                fcntl.flock(lock_handle.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                if fcntl is not None:
                    fcntl.flock(lock_handle.fileno(), fcntl.LOCK_UN)


@app.get("/topic/<topic_id>")
def topic_timeline(topic_id):
    if not _re.fullmatch(r"[A-Za-z0-9._:-]{1,96}", str(topic_id or "")):
        abort(404)
    issues = _issue_store().list_issues()
    timeline = judgment.build_topic_timeline(
        issues, topic_id, overrides=_topic_overrides()
    )
    if not timeline:
        abort(404)
    return render_template(
        "topic_timeline.html",
        topic_id=topic_id,
        topic_title=timeline[0]["title"],
        timeline=timeline,
    )


# 问句型查询的标志词（命中则走「AI 综合回答」，否则纯列卡片）
_Q_MARKERS = ("?", "？", "啥", "什么", "怎么", "如何", "为什么", "哪些", "哪几", "哪个",
              "对比", "区别", "总结", "概况", "趋势", "看法", "观点", "这周", "本周",
              "最近", "有什么", "讲了", "聊了", "发生", "盘点", "现状")


def _is_question(q):
    return any(m in q for m in _Q_MARKERS)


@app.route("/search")
def search():
    query = (request.args.get("q") or "").strip()
    if not query:
        return render_template(
            "search.html", query="", results=[], answer="",
            answer_citation_ids=[], answer_citations={},
            answer_fallback=False, error="",
        )

    records = load_archive_records()
    import embeddings
    import today_signal
    try:
        hits = embeddings.search(query, records)
    except embeddings.EmbeddingError as e:
        return render_template(
            "search.html", query=query, results=[], answer="",
            answer_citation_ids=[], answer_citations={},
            answer_fallback=False, error=str(e),
        )
    except Exception as e:
        print(f"[ERROR] 语义搜索失败: {e}")
        return render_template(
            "search.html", query=query, results=[], answer="",
            answer_citation_ids=[], answer_citations={},
            answer_fallback=False, error="语义搜索出错，请稍后重试。",
        )

    # 语义相似度是检索信号，不是内容 AI 初评。
    results = []
    for rec, score in hits:
        rec = dict(rec)
        rec["similarity_pct"] = round(score * 100)
        results.append(rec)

    # 问句型查询 → 综合「库 + 本周 AI HOT」生成一段 AI 回答（智能判断；失败不影响列表）
    answer = ""
    answer_citation_ids = []
    answer_citations = {}
    answer_fallback = False
    if _is_question(query):
        try:
            bundle = today_signal.answer_query_bundle(query, results)
            candidate_answer = str(bundle.get("answer") or "")
            requested_ids = list(bundle.get("citation_ids") or []) if candidate_answer else []
            supplied_citations = dict(bundle.get("citations") or {}) if candidate_answer else {}
            for citation_id in requested_ids:
                source = supplied_citations.get(citation_id)
                if not isinstance(source, dict):
                    continue
                is_external = source.get("is_external") is True
                url = _safe_url(source.get("url"), external_only=is_external)
                if not url:
                    continue
                answer_citation_ids.append(citation_id)
                answer_citations[citation_id] = {
                    "title": source.get("title") if isinstance(source.get("title"), str) else "",
                    "url": url,
                    "source": source.get("source") if isinstance(source.get("source"), str) else "",
                    "published_at": source.get("published_at") if isinstance(source.get("published_at"), str) else "",
                    "is_external": is_external,
                }
            if answer_citation_ids and len(answer_citation_ids) == len(requested_ids):
                answer = today_signal.validated_answer_text(
                    candidate_answer, answer_citation_ids
                )
        except Exception as e:
            print(f"[WARN] AI 回答生成失败: {e}")
        if answer:
            results = results[:4]  # 有回答时，卡片只留少量「依据」，不刷屏
        else:
            answer_citation_ids = []
            answer_citations = {}
            answer_fallback = True

    show_ai_rating_disclaimer = any(
        normalize_score_verdict(record.get("score_verdict"))
        for record in results
    )
    return render_template(
        "search.html", query=query, results=results, answer=answer,
        answer_citation_ids=answer_citation_ids,
        answer_citations=answer_citations,
        answer_fallback=answer_fallback,
        show_ai_rating_disclaimer=show_ai_rating_disclaimer,
        error="",
    )


@app.route("/article/<record_id>")
def detail(record_id):
    records = load_archive_records()
    article = next((r for r in records if r["id"] == record_id), None)
    if not article:
        abort(404)
    article = dict(article)
    article["link"] = _safe_url(article.get("link"), external_only=True)

    # 相关推荐（基于向量索引，零 API 成本；索引缺失/出错时静默跳过）
    related = []
    try:
        import embeddings
        for rec, score in embeddings.related(record_id, records):
            rec = dict(rec)
            rec["similarity_pct"] = round(score * 100)
            related.append(rec)
    except Exception as e:
        print(f"[WARN] 相关推荐生成失败: {e}")

    return render_template("detail.html", article=article, related=related)


@app.post("/ingest")
@admin_auth.admin_required
def ingest():
    """加入深度库：创建本地 job，后台抓取 YouTube → 改写 → 重建索引。"""
    import ingest_jobs
    body = request.get_json(silent=True) or {}
    url = body.get("url") or request.args.get("url", "")
    title = body.get("title") or request.args.get("title", "")
    job = ingest_jobs.start_job(url, title=title)
    if job.get("status") == "bad_url":
        return job, 400
    return job


@app.route("/admin/xhs/<issue_date>.zip")
@admin_auth.admin_required
def export_xhs(issue_date):
    """导出小红书图组：已发布简报渲染成 3:4 竖版 PNG + 文案.txt，打包 zip。
    需本机/服务器有 Chrome（VPS 需 apt 装 chromium）。GET，读取已发布快照，不改数据。"""
    import io
    import tempfile
    import zipfile
    try:
        validate_issue_date(issue_date)
    except (ValueError, DailyIssueValidationError):
        abort(404)
    try:
        issue = _issue_store().get(issue_date)
    except DailyIssueCorrupt:
        abort(503)
    if not issue:
        abort(404)
    import xhs_card
    with tempfile.TemporaryDirectory() as tmp:
        results = xhs_card.render_issue_cards(issue, tmp)
        rendered = [(name, Path(tmp) / name) for name, ok, _ in results if ok]
        if not rendered:
            errs = "；".join(err for _, ok, err in results if not ok and err)[:300]
            return {"status": "render_failed",
                    "message": f"图片渲染失败（可能缺 Chrome）：{errs}"}, 503
        caption = xhs_card.build_caption(issue)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for name, path in rendered:
                zf.write(path, name)
            if caption:
                zf.writestr("文案.txt", caption)
    buf.seek(0)
    return send_file(buf, mimetype="application/zip", as_attachment=True,
                     download_name=f"xhs-{issue_date}.zip", max_age=0)


@app.route("/ingest/status")
@admin_auth.admin_required
def ingest_status():
    import ingest_jobs
    job_id = request.args.get("job_id", "")
    job = ingest_jobs.get_job(job_id)
    if not job:
        return {"status": "not_found"}, 404
    return job


@app.route("/signal/attention", methods=["POST"])
@admin_auth.admin_required
def signal_attention():
    """处理“热议浮现”提示：用户可手动加入首页，或先不加。"""
    body = request.get_json(silent=True) or {}
    item_id = str(body.get("item_id") or "").strip()
    action = str(body.get("action") or "").strip()
    if not item_id or action not in {"promote", "dismiss"}:
        return {"status": "bad_request"}, 400
    try:
        import today_signal
        cache = today_signal.read_signal_cache() or {}
        if action == "promote":
            updated, changed = today_signal.promote_attention_item(cache, item_id)
            kind = "promote_attention"
        else:
            updated, changed = today_signal.dismiss_attention_item(cache, item_id)
            kind = "dismiss_attention"

        if changed:
            # 同步写一条正向/选择日志；先不加不作为负反馈，只记录真实生效的用户选择。
            log = Path(__file__).parent / "data" / "clicks.log"
            log.parent.mkdir(parents=True, exist_ok=True)
            rec = {
                "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
                "kind": kind,
                "label": str(body.get("label", ""))[:120],
                "href": str(body.get("href", ""))[:300],
                "slot": "attention",
                "source": str(body.get("source", ""))[:80],
                "item_id": item_id[:80],
            }
            with open(log, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        return {
            "status": "ok" if changed else "not_found",
            "signals": len(updated.get("signals") or []),
            "attention": len(updated.get("attention") or []),
        }
    except Exception as e:
        print(f"[WARN] 热议浮现处理失败: {e}")
        return {"status": "error"}, 500


@app.route("/track", methods=["POST"])
def track():
    """极轻点击埋点：记录今日必读/卡片被点了什么，写本地日志 data/clicks.log
    （供日后判断"哪些内容对 AI 产品人真有用"）。永不报错、不阻塞。"""
    try:
        data = request.get_json(force=True, silent=True) or {}
        rec = {
            "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
            "kind": str(data.get("kind", ""))[:20],
            "label": str(data.get("label", ""))[:120],
            "href": str(data.get("href", ""))[:300],
            "slot": str(data.get("slot", ""))[:40],
            "source": str(data.get("source", ""))[:80],
            "item_id": str(data.get("item_id", ""))[:80],
        }
        log = Path(__file__).parent / "data" / "clicks.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        with open(log, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:
        pass
    return ("", 204)


@app.route("/cover-local/<name>")
def cover_local(name):
    """从本地 archive 目录返回封面图（博客读 archive 模式下用）"""
    if "/" in name or ".." in name:
        abort(404)
    d = Path(__file__).parent.parent / "archive" / name
    covers = sorted(d.glob("cover.*")) if d.is_dir() else []
    if not covers:
        abort(404)
    return send_file(covers[0], max_age=86400)


@app.route("/article/<record_id>/quote-card.png")
def quote_card(record_id):
    """文字金句卡（无视频帧）：按（记录, 序号, 金句文本 hash）缓存，
    未命中时 headless Chrome 同步渲染（1-2 秒，单人使用可接受）。
    金句 hash 进缓存键——select-quotes 重排后不会出旧卡。"""
    article = next((r for r in load_archive_records() if r["id"] == record_id), None)
    if not article:
        abort(404)
    quotes = article.get("key_quotes") or []
    try:
        i = int(request.args.get("i", "0"))
    except ValueError:
        abort(404)
    if not (0 <= i < len(quotes)):
        abort(404)

    import text_card
    text = text_card.normalize_quote(quotes[i])
    if not text:
        abort(404)
    h = hashlib.sha1(text.encode("utf-8")).hexdigest()[:8]
    out = Path(__file__).parent / "data" / "quote_cards" / f"textcard-{record_id}-{i}-{h}.png"
    if not out.exists():
        name, role = text_card.resolve_attribution({
            "guest_info": article.get("guest_info"),
            "guests": article.get("guests"),
            "uploader": article.get("creator"),
        })
        ok, err_msg = text_card.render_text_card(
            text, name, role, article.get("title", ""),
            article.get("platform", ""), out)
        if not ok:
            print(f"[WARN] 金句卡渲染失败: {err_msg}")
            abort(503)
    # max_age=0：金句 hash 只在服务端文件名里，URL 不变——浏览器缓存会在
    # select-quotes 重排后拆穿「不出旧卡」的承诺，禁用浏览器缓存（服务端有文件缓存）
    return send_file(out, max_age=0)


def _daily_card_key(cached):
    """日卡缓存键：generated_at + 信号/breaking 的 item_id 摘要。
    只用 generated_at 不够——手动 promote 会改 signals 但不改生成时间，
    纯时间键会把 promote 前的旧卡分享出去。"""
    gen = str(cached.get("generated_at") or "")
    sig_ids = ",".join(str(s.get("item_id") or "") if isinstance(s, dict) else ""
                       for s in (cached.get("signals") or []))
    brk = str(((cached.get("breaking") or {}) or {}).get("item_id") or "")
    return hashlib.sha1(f"{gen}|{brk}|{sig_ids}".encode("utf-8")).hexdigest()[:8]


@app.route("/signal-card.png")
def signal_card():
    """今日 AI 判断日卡：横版 1920×1080，同事扫一眼等于看完当天判断。
    缓存按内容键（一天正常只渲一次）；过期缓存照常出卡（用户可能晚发），
    卡上日期如实标注。"""
    import today_signal
    cached = today_signal.read_signal_cache()
    if not cached or not (cached.get("signals") or cached.get("breaking")):
        abort(404)
    import text_card
    gen = str(cached.get("generated_at") or "")
    out = Path(__file__).parent / "data" / "quote_cards" / f"dailycard-{_daily_card_key(cached)}.png"
    if not out.exists():
        ok, err_msg = text_card.render_daily_card(cached, out, date_str=gen[:10])
        if not ok:
            print(f"[WARN] 今日卡渲染失败: {err_msg}")
            abort(503)
    return send_file(out, max_age=0)


# ── 启动 ──────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    # 默认只监听本机且关闭 debug：Werkzeug 调试器可执行任意代码，
    # 配 0.0.0.0 等于向所在网络开远程后门。开发需要热重载/局域网访问时
    # 用 FLASK_DEBUG=true / BLOG_HOST=0.0.0.0 显式打开。
    app.run(
        debug=os.getenv("FLASK_DEBUG", "").lower() == "true",
        host=os.getenv("BLOG_HOST", "127.0.0.1"),
        port=int(os.getenv("BLOG_PORT", "5055")),
    )
