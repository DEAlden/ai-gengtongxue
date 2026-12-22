"""Validate the agent's public-source record. Reads one JSON file, never fetches its URLs."""

import datetime as dt
import hashlib
import ipaddress
import json
import re
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit, unquote

LABELS = {"checked": "已查原文", "lead": "线索待核", "missing": "未取得"}


def _url(value):
    if not value:
        return ""
    try:
        u = urlsplit(value)
        host = u.hostname or ""
        if (
            u.scheme != "https"
            or not host
            or "." not in host
            or u.username is not None
            or u.password is not None
            or u.port not in (None, 443)
            or re.search(r"[\s\\<>\"'%]", u.netloc)
            or re.search(r"[\s\\<>\"\x00-\x1f]", value)
            or host.lower().endswith((".local", ".internal", ".localhost"))
        ):
            return ""
        try:
            ipaddress.ip_address(host)
        except ValueError:
            pass
        else:
            return ""
        if not re.fullmatch(r"[a-z0-9][a-z0-9.-]*[a-z0-9]", host) or ".." in host:
            return ""
        if re.search(
            r"[\x00-\x1f\\]|(?:key|signature|bearer|token|access_token|password|credential|secret)(?:=|/)",
            unquote(value),
            re.I,
        ):
            return ""
        if u.query and not re.fullmatch(
            r"(?:id|forum|noteId)=[A-Za-z0-9._~-]+", u.query
        ):
            return ""
        if re.search(
            r"(?i)(?:token|sig(?:nature)?|auth|key|password|credential)=", value
        ):
            return ""
        return value
    except (ValueError, TypeError):
        return ""


def _field(row, key, limit=400):
    val = row.get(key, "")
    if not isinstance(val, str) or len(val) > limit:
        raise ValueError("字段 " + key + " 应为限定长度的文字")
    if key == "url" and any(ch.isspace() for ch in val):
        raise ValueError("公开链接不能含空格或控制字符")
    return " ".join(val.split())


def read_record(path, sources):
    p = Path(path)
    if p.is_symlink() or not p.is_file() or p.stat().st_size > 1_000_000:
        raise ValueError("请提供小于 1 MB 的常规 JSON 文件")
    raw = p.read_bytes()
    entries = json.loads(raw.decode("utf-8-sig"))
    if not isinstance(entries, list) or not 1 <= len(entries) <= 250:
        raise ValueError("资料记录应为含 1 至 250 项的 JSON 数组")
    clean = []
    seen = set()
    for n, row in enumerate(entries, 1):
        if not isinstance(row, dict):
            raise ValueError(f"第 {n} 项应为对象")
        s = {
            k: _field(row, k, 2048 if k == "url" else 500)
            for k in (
                "title",
                "status",
                "url",
                "version",
                "location",
                "note",
                "accessed",
                "file",
            )
        }
        if not s["title"] or s["status"] not in LABELS or not s["note"]:
            raise ValueError(f"第 {n} 项须提供标题、状态和实际发现或未核原因")
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", s["accessed"]):
            raise ValueError(f"第 {n} 项须给出检索日期 YYYY-MM-DD")
        dt.date.fromisoformat(s["accessed"])
        if s["url"] and not _url(s["url"]):
            raise ValueError(
                f"第 {n} 项请改用不含身份、签名或跟踪参数的公开 HTTPS 永久链接"
            )
        if not s["url"] and s["status"] != "missing":
            raise ValueError(f"第 {n} 项缺少来源链接")
        if s["status"] == "checked" and not (s["location"] and s["version"]):
            raise ValueError(f"第 {n} 项标为已查原文，需提供版本和原始位置")
        if s["file"]:
            f = s["file"]
            if (
                f not in sources
                or sources[f]["status"] != "已读取"
                or Path(f).name != f
            ):
                raise ValueError(
                    f"第 {n} 项绑定的文件未在本次输入中成功读取。不要写入本机路径"
                )
            s["sha256"] = sources[f]["sha256"]
            s["role"] = sources[f]["role"]
        unique = (s["url"] or s["title"], s["location"], s["note"])
        if unique in seen:
            continue
        seen.add(unique)
        s["state"] = LABELS[s["status"]]
        clean.append({k: v for k, v in s.items() if v})
    return dict(
        entries=clean,
        counts=dict(Counter(s["status"] for s in clean)),
        sha256=hashlib.sha256(raw).hexdigest(),
    )


def capture(a):
    path = a.args.sources
    if path is None:
        return
    try:
        a.public_sources = read_record(path, a.sources)
    except (ValueError, OSError, TypeError, UnicodeError, RecursionError) as exc:
        a.failed.append("public_sources")
        reason = (
            str(exc)
            if isinstance(exc, ValueError) and not isinstance(exc, UnicodeError)
            else "检查文件格式和读取权限"
        )
        a.warn("公开资料记录未通过核对，未载入。" + reason[:155])
        return
    for k, v in a.public_sources["counts"].items():
        a.counts["source_" + k] = v


def display(a):
    if not a.public_sources:
        return "本次没有附带公开检索记录。仅凭本报告无法确认 Agent 检索了哪些外部资料。"
    cnt = a.public_sources["counts"]
    return "　".join(f"{label} {cnt.get(s, 0)} 项" for s, label in LABELS.items())
