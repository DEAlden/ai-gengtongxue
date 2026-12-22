"""Portable evidence package. Escape manuscript content and keep reports offline."""

import base64, csv, html, json, re
from pathlib import Path
from collections import Counter
import source_record
import cv2 as cv
import numpy as np


def h(x):
    return html.escape(str(x), quote=True)


def text(x):
    return re.sub(r"([\x60*_[\]\\|])", r"\\\1", h(x).replace("\n", " "))


def safe(v):
    if isinstance(v, str) and v.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + v
    return v


def coordinates(out, name, fields):
    dest = name + ".csv"
    with (out / dest).open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(fields.keys())
        w.writerows(zip(*fields.values()))
    return dest


def panels(out, name, items):
    paths = []
    for i, (gray, bb) in enumerate(items):
        img = cv.cvtColor(gray, cv.COLOR_GRAY2BGR)
        cv.rectangle(img, bb[:2], bb[2:], (22, 64, 230), max(2, img.shape[1] // 320))
        file = f"{name}-{i + 1}.png"
        (out / file).write_bytes(cv.imencode(".png", img)[1].tobytes())
        paths.append(file)
    return paths


def compact(f):
    return {k: v for k, v in f.items() if k != "plot"}


def write_json(p, obj):
    p.write_text(
        json.dumps(
            obj,
            indent=2,
            ensure_ascii=False,
            allow_nan=False,
            default=lambda v: v.item() if isinstance(v, np.generic) else str(v),
        ),
        encoding="utf-8",
    )


def save(a):
    out = a.out
    data = a.results()
    payload = dict(data, findings=[compact(f) for f in a.findings])
    write_json(out / "audit.json", payload)
    if a.pdf_tables:
        write_json(out / "pdf_tables.json", a.pdf_tables)
    if a.curves:
        with (out / "curves.csv").open("w", newline="", encoding="utf-8") as stream:
            w = csv.writer(stream)
            w.writerow(["location", "index", "x", "y", "color", "width"])
            for c in a.curves:
                for j, (x, y) in enumerate(zip(c["x"], c["y"])):
                    w.writerow([safe(c["where"]), j, x, y, c["color"], c["width"]])
    blocks = [
        "# ai-gengtongxue　论文与实验记录核查",
        "",
        f"本次读取 {len(a.sources)} 份材料，提取 {len(a.curves)} 条折线、{len(a.images)} 个位图对象和 {a.counts['tables']} 个表格或数据区域。",
        "清单按可复算差异和待核线索区分。没有命中只代表当前材料与规则的检查结果，动机和责任需要独立调查。",
        "",
        "## 公开资料检索",
        "",
        source_record.display(a),
        "",
    ]
    for s in a.public_sources.get('entries',[]):
        blocks += ["",f"### {s['state']}　{text(s['title'])}", "",
                   ' / '.join(text(s[k]) for k in ('accessed','version','location') if s.get(k)),
                   "",text(s['note'])]
        if s.get("url"):blocks+=["", "<"+s["url"]+">"]
        if s.get("sha256"):blocks+=["", "本次输入　"+text(s["file"])+"　SHA-256　"+s["sha256"]]
    blocks+=["","## 文件与限制",""]
    blocks.extend(
        "- " + text(k) + "，" + text(v["status"]) for k, v in a.sources.items()
    )
    blocks.extend("- " + text(s) for s in a.warnings + limits(a))
    if a.trace:
        blocks += ["", f"[证据对照表（{len(a.trace)} 行）](evidence.csv)", ""]
    blocks += ["", "## 清单", ""]
    for f in a.findings:
        blocks += [
            f"### {f['id']} {text(f['title'])}",
            "",
            text(f["level"]) + "。" + " / ".join(text(v) for v in f["where"]),
            "",
            text(f["observation"]),
            "",
            text(f["followup"]),
            "",
        ]
        if f.get("coordinates"):
            blocks += ["[逐点数据](" + f["coordinates"] + ")", ""]
    if not a.findings:
        blocks.append("当前检查项未返回疑点，请查看上述覆盖范围。")
    (out / "report.md").write_text("\n".join(blocks), encoding="utf-8")
    (out / "report.html").write_text(document(a, data), encoding="utf-8")


def limits(a):
    v = [
        "脚本依据本次输入做本地比对。公开资料条目由 Agent 记录，脚本不自动验证网页内容。未执行被查代码或重跑训练。署名、伦理、同行评审和披露情况需要人工核实。"
    ]
    if any("pages" in z for z in a.sources.values()):
        v.append(
            "PDF 表头和行列为启发式识别，需看原页。仅对连续矢量折线做随机数核对。PDF 纵轴为页面 y 坐标的负值，单位为 PDF 点。"
        )
    if a.counts["rng_series"]:
        v.append(
            "模拟模板采用有限的常用随机种子，匹配可能来自已说明的模拟或示意图。对照误差不是统计显著性。"
        )
    if a.counts["rng_low_information"]:
        v.append(
            f"有 {a.counts['rng_low_information']} 条波动不足的序列未参与随机数模板比对。"
        )
    if not a.counts["rng_series"] and not a.args.skip_rng:
        v.append("未找到可做模拟序列比对的输入，不能据此排除曲线异常。")
    if not a.counts["sample_records"] and not a.counts["runs_checked"]:
        v.append("缺少已识别的样本清单和逐次运行数据，未核验实际划分和种子汇总。")
    if a.args.onset:
        v.append(f"本次加入分段趋势参数 {a.args.onset}，需说明参数来源。")
    if a.counts["video_files"]:
        v.append("视频只比较文件摘要，未逐帧核对。")
    if a.images:
        v.append(
            "图像比对覆盖完整像素与部分局部变换。纹理过少、拼接边界和复杂修图需另查。"
        )
    return v


def chart(f):
    y, p = f["plot"]
    n = len(y)
    lo, hi = min(y + p), max(y + p)
    span = hi - lo or 1
    xp = lambda i: 70 + 662 * i / (n - 1)
    yp = lambda v: 18 + 129 * (hi - v) / span

    def poly(z, c, d):
        xy = " ".join(f"{xp(i):.2f},{yp(v):.2f}" for i, v in enumerate(z))
        return f'<polyline points="{xy}" fill="none" stroke="{c}" stroke-width="2.2" stroke-dasharray="{d}"/>'

    t = f["details"].get("test_indices")
    cut = xp(t[0]) if t else None
    shade = (
        f'<rect x="{cut}" y="10" width="{732 - cut}" height="147" fill="#dfeeea"/>'
        if cut
        else ""
    )
    labels = ("输入坐标", "重建曲线") if t else ("后一条曲线", "变换后的前一条")
    if t and f["details"]["signal"] == "difference":
        labels = ("输入曲线差值", "重建差值")
    if f["code"] == "mean_path":
        labels = ("同色粗线", "细线等权均值")
    if f["code"].startswith("plot_"):
        labels = ("待核序列", "模拟序列拟合")
    grid = ""
    for v in [lo, (lo + hi) / 2, hi]:
        grid += f'<path d="M70 {yp(v)} H732" stroke="#c7d5d8" stroke-width=".65"/><text x="64" y="{yp(v) + 4}" text-anchor="end">{v:.5g}</text>'
    for i in [0, t[0], n - 1] if t else [0, n - 1]:
        grid += f'<text x="{xp(i)}" y="174" text-anchor="middle">{i}</text>'
    info = "浅绿区域为未参与拟合的点" if t else "横轴按相对位置对齐"
    return f"""<figure><div class="legend"><span style="color:#155768">━　{labels[0]}</span><span style="color:#b44517">┄　{labels[1]}</span><span>{info}</span></div>
    <svg role="img" aria-label="原始数据与匹配结果" viewBox="0 0 752 185" font-size="12" fill="#576773">{shade}{grid}{poly(y, "#155768", "none")}{poly(p, "#cc572d", "5 4")}</svg></figure>"""


def card(a, f):
    fact = "fact" if f["level"] == "可复算差异" else ""
    extra = chart(f) if "plot" in f else ""
    if f.get("panels"):
        extra += '<div class="pics">'
        for path in f["panels"]:
            b = base64.b64encode((a.out / path).read_bytes()).decode()
            extra += (
                f'<img loading="lazy" alt="匹配区域" src="data:image/png;base64,{b}">'
            )
        extra += "</div>"
    if f.get("coordinates"):
        name = f["coordinates"]
        b = base64.b64encode((a.out / name).read_bytes()).decode()
        extra += f'<a class="download" download="{name}" href="data:text/csv;base64,{b}">保存逐点对照 CSV</a>'
    if f["details"]:
        extra += (
            "<details><summary>查看数值和参数</summary><pre>"
            + h(json.dumps(f["details"], ensure_ascii=False, indent=2))
            + "</pre></details>"
        )
    return f'''<article class="record" data-group="{h(f["title"])}"><div class="row"><h3><span class="key">{f["id"]}</span>{h(f["title"])}</h3>
    <span class="tag {fact}">{f["level"]}</span></div><p class="loc">{"　/　".join(map(h, f["where"]))}</p>
    <p>{h(f["observation"])}</p>{extra}<p class="next">{h(f["followup"])}</p></article>'''


def source_panel(a):
    summary=h(source_record.display(a))
    records=a.public_sources.get('entries',[])
    if not records:return '<p class="muted">'+summary+'</p>'
    rows=[]
    for s in records:
        label=h(s['title'])
        if s.get('url'):
            label=f'<a href="{h(s["url"])}" target="_blank" rel="noreferrer noopener">{label}</a>'
        loc=" / ".join(h(s[k]) for k in ('version','location','accessed') if s.get(k))
        mark=f"<div class='muted'>本次输入　{h(s['file'])}　SHA-256　{h(s['sha256'])}</div>" if s.get("file") else ""
        rows.append(f'<div class="sourceitem"><b>{h(s["state"])}</b>　{label}<div class="muted">{loc}</div><p>{h(s["note"])}</p>{mark}</div>')
    return f'<details open class="sources"><summary>公开资料检索　{summary}</summary>{"".join(rows)}</details>'

def evidence_panel(a):
    if not a.trace:
        return ""
    download = base64.b64encode((a.out / "evidence.csv").read_bytes()).decode()
    rows = []
    for t in a.trace:
        row = "".join(
            "<td>" + h(t[k]) + "</td>"
            for k in ("kind", "where", "statement", "target", "observed", "status")
        )
        rows.append("<tr>" + row + "</tr>")
    return f"""<details class="trace"><summary>证据对照表（{len(rows)} 行）</summary>
    <p>表中保留已吻合的设置、未确认的对应关系和需要复查的差异。静态匹配不能确认实际运行配置。</p>
    <a class="download" download="evidence.csv" href="data:text/csv;base64,{download}">导出证据表 CSV</a>
    <div class="trace-scroll"><table><thead><tr><th>核查项</th><th>位置</th><th>原文或观察</th><th>对照位置</th><th>对照值或记录号</th><th>状态</th></tr></thead><tbody>{"".join(rows)}</tbody></table></div></details>"""


def group_cards(a):
    # Group same-page comparisons for display only, without suppressing any evidence.
    by_key={}
    for f in a.findings:
        group_key=f['id']
        if f['code'] in ('image_exact','image_region','curve_affine') and len(f['where'])==2:
            p=[re.match(r'^(.+?，PDF 第 \d+ 页)，',x) for x in f['where']]
            if all(p) and p[0][1]==p[1][1]:
                group_key=(f['code'],p[0][1])
        by_key.setdefault(group_key,[]).append(f)
    cards=[]
    for key,fs in by_key.items():
        if len(fs)<2:
            cards.append(card(a,fs[0]))
            continue
        heading=h(key[1])+'　'+h(fs[0]['title'])
        rows=''.join(card(a,v) for v in fs)
        cards.append(f'<details class="similar"><summary>{heading}　<span>{len(fs)} 条</span></summary><p>先核对图注、共用输入、架构示意和坐标轴，再逐项看证据。这里按页面归类，保留全部提示。</p>{rows}</details>')
    return ''.join(cards)

def document(a, data):
    stats = [
        ("输入材料", len(a.sources)),
        ("提取的曲线", len(a.curves)),
        ("表格与数据区域", a.counts["tables"]),
        ("核查记录", len(a.findings)),
    ]
    names = list(a.sources)
    info = "、".join(names[:3]) + (" 等" if len(names) > 3 else "")
    if a.args.pages:
        info += "　/　PDF 页码 " + ",".join(map(str, a.args.pages))
    stat = "部分步骤未完成" if a.failed else "已完成本次筛查"
    if not a.findings and not a.failed:
        stat = "在本次检查范围内未发现匹配"
    config = {k: data[k] for k in ["sources", "options", "runtime", "counts"]}
    subs = dict(
        DATE=h(data["created"][:10]),
        NAME=h(info),
        STATUS=stat,
        STATS="".join(f'<div class="stat"><b>{v}</b>{k}</div>' for k, v in stats),
        WARN="".join(f'<p class="status">{h(s)}</p>' for s in a.warnings[:3]),
        LIMITS="<ul>"
        + "".join(f"<li>{h(v)}</li>" for v in a.warnings + limits(a))
        + "</ul>",
        SOURCES=source_panel(a),
        TRACE=evidence_panel(a),
        FILES="<pre>" + h(json.dumps(config, ensure_ascii=False, indent=2)) + "</pre>",
        OPTIONS="".join(
            f'<option value="{h(k)}">{h(k)} ({v})</option>'
            for k, v in Counter(f["title"] for f in a.findings).items()
        ),
        CARDS=group_cards(a),
    )
    template = Path(__file__).with_name("view.html").read_text(encoding="utf-8")
    return re.sub(r"@@([A-Z]+)@@", lambda m: subs[m[1]], template)
