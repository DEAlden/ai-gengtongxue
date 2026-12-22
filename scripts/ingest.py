"""Read only the paths supplied on the command line. Never open links or run attachments."""

import csv, json, re, io, zipfile, math
import pymupdf
from defusedxml import ElementTree as ET
from curves import vector_lines
import plots
from tables import analyse, num
from media import image
from language import inspect_code, read_text

pymupdf.TOOLS.mupdf_display_errors(False)
pymupdf.TOOLS.mupdf_display_warnings(False)


def pdf_rows(a, src, loc, page):
    # Use text geometry rather than assume that LaTeX tables have vertical borders.
    lines = []
    words = page.get_text("words")
    # Conference PDFs often place consecutive review line numbers in the left margin.
    margin = [
        w
        for w in words
        if w[0] < page.rect.width * 0.16 and re.fullmatch(r"[0-9]{3,5}", w[4])
    ]
    groups = {}
    for w in margin:
        groups.setdefault(round(w[0]), []).append(w)
    skip = set()
    for column in groups.values():
        c = sorted(column, key=lambda w: w[1])
        if (
            len(c) >= 12
            and sum(int(v[4]) == int(u[4]) + 1 for u, v in zip(c, c[1:]))
            > len(c) * 0.82
        ):
            skip.update((u[0], u[1], u[4]) for u in c)
    a.counts["review_line_numbers_removed"] += len(skip)
    for w in sorted(
        (w for w in words if (w[0], w[1], w[4]) not in skip),
        key=lambda x: ((x[1] + x[3]) / 2, x[0]),
    ):
        if len(w) < 5:
            continue
        x = (w[0] + w[2]) / 2
        y = (w[1] + w[3]) / 2
        if not lines or y - lines[-1][0] > 2.4:
            lines.append((y, []))
        lines[-1][1].append((x, w[4], w[0], w[2]))
    chunks = []
    partial_rows=[]; has_cost=False
    for n, (y, line) in enumerate(lines):
        line.sort()
        # Superscripts often flatten to "2.3 · 1019". Avoid silently treating the
        # exponent as a result column. Preserve the leading score cells only.
        for j in range(2,len(line)-1):
            if (line[j][1] in ("·","×","⋅") and re.fullmatch(r"10\^?[+−-]?\d{1,3}",line[j+1][1])
                and num(line[j-1][1]) is not None and any(num(t[1]) is not None for t in line[:j-1])):
                a.counts["scientific_suffix_skipped"]+=1
                has_cost=True
                line=line[:j-1]
                a.warn(loc+" 部分行末含科学计数法。仅尝试读取前方能对齐的成绩列，计算成本及缺项行请回看原页。")
                break
        ids = [j for j, z in enumerate(line) if num(z[1]) is not None]
        if len(ids) < 2:
            if len(ids)==1 and ids[0]>0 and ids[0]==len(line)-1:
                name=" ".join(t[1] for t in line[:-1])
                if len(name)<75 and re.search(r"[A-Za-z\u4e00-\u9fff]",name):
                    partial_rows.append((n,line[0][2],line[-1][0],name,line[-1][1]))
            continue
        # Collect only rows with a label immediately before a numeric suffix.
        end = len(line)
        beg = end
        while beg > 0 and (
            num(line[beg - 1][1]) is not None
            or line[beg - 1][1] in ("-", "–", "—", "±", "−")
        ):
            beg -= 1
        if not 0 < beg < end - 1 or beg > 13 or end - beg > 42:
            continue
        # A dash in a venue column is not the first numeric score. Only shift if the
        # remaining positions align with another row already on this page.
        if line[beg][1] in ("–", "—", "-", "−") and any(
            len(line) - beg - 1 == len(c[-1][1])
            and y - c[-1][0] <= 42
            and max(abs(t[0] - z) for t, z in zip(line[beg + 1 :], c[-1][1])) <= 7.5
            for c in chunks[-8:]
        ):
            beg += 1
        title = " ".join(t[1] for t in line[:beg]).strip(" –—-")
        if len(title) > 85 or not re.search(r"[A-Za-z\u4e00-\u9fff]", title):
            continue
        coords = [t[0] for t in line[beg:]]
        if any(t[1] == "±" for t in line[beg:]):
            continue
        cells = [title] + [t[1] for t in line[beg:]]
        ready = False
        for c in reversed(chunks[-8:]):
            if y - c[-1][0] > 42:
                continue
            if (
                len(coords) == len(c[-1][1])
                and max(abs(x - z) for x, z in zip(coords, c[-1][1])) <= 7.5
            ):
                c.append((y, coords, cells, n))
                ready = True
                break
        if not ready:
            chunks.append([(y, coords, cells, n)])
    for idx, c in enumerate(chunks):
        if len(c) < 2:
            continue
        y, xx, _, n = c[0]
        headers = []
        header_row=None
        for row_id in reversed(range(max(0,n-5),n)):
            py,ln=lines[row_id]
            if y - py > 48 or sum(num(t[1]) is not None for t in ln) >= 2:
                continue
            cols = [[] for _ in xx]
            for x, s, x0, x1 in sorted(ln):
                j = min(range(len(xx)), key=lambda k: abs(xx[k] - x))
                gap = min([abs(xx[j] - v) for k, v in enumerate(xx) if j != k] or [30])
                if abs(x - xx[j]) < max(9, gap * 0.49):
                    cols[j].append(s)
            if any(num(s) is not None for col in cols for s in col):continue
            if sum(map(bool, cols)) >= math.ceil(len(xx) / 2):
                header_row=row_id
                headers = [
                    " ".join(v) if v else "col" + str(j + 1) for j, v in enumerate(cols)
                ]
                break
        if not headers:
            headers = ["col" + str(j + 1) for j in range(len(xx))]
        if headers[-1].startswith("col") and len(xx) > 1:
            for py, ln in reversed(lines[max(0, n - 6) : n]):
                if y - py > 48:
                    continue
                if any(
                    abs(x - xx[-1]) < min(16, (xx[-1] - xx[-2]) * 0.48)
                    and s.rstrip(".").lower()
                    in ("average", "avg", "mean", "均值", "平均")
                    for x, s, _, _ in ln
                ):
                    headers[-1] = "Avg"
                    break
        values={z[3]:z[2] for z in c}
        # In mixed score/cost tables retain a one-cell row only when the left
        # edge and the score position both match. Leave other cells empty.
        if has_cost and header_row is not None and len(c)>=3 and len(xx)==2:
            left=lines[n][1][0][2]
            for item,l,x,title,value in partial_rows:
                if not header_row<item<c[-1][3] or item in values or abs(l-left)>3:continue
                j=min(range(len(xx)),key=lambda k: abs(xx[k]-x))
                if abs(xx[j]-x)<=min(6,abs(xx[1]-xx[0])*.3):
                    z=[title,"",""];z[j+1]=value;values[item]=z
                    a.counts["partial_score_rows"]+=1
            y=lines[min(values)][0]
        rows=[["method"]+headers]+[values[i] for i in sorted(values)]
        label = f"{loc}，表格区域 {idx + 1}，纵坐标 {y:.1f} 至 {c[-1][0]:.1f} pt"
        analyse(a, src, label, rows, "pdf")
        a.pdf_tables.append(dict(where=label, rows=rows))
    return sum(len(c) >= 2 for c in chunks)


def pdf(a, src, f):
    with pymupdf.open(f) as doc:
        if doc.needs_pass:
            raise ValueError("加密文件需要密码，未读取内容")
        pages = a.args.pages or list(range(1, len(doc) + 1))
        snap = a.sources[src]
        snap.update(pages=len(doc), pages_read=[], table_regions=0, lines=0)
        before = len(a.curves)
        textpages = 0
        for n in pages:
            if n > len(doc):
                a.warn(f"{src} 没有第 {n} 页。")
                continue
            p = doc[n - 1]
            loc = f"{src}，PDF 第 {n} 页"
            snap["pages_read"].append(n)
            txt = p.get_text(sort=True)
            if len(txt.strip()) > 20:
                textpages += 1
            read_text(a, src, loc, txt)
            try:
                vector_lines(a, p, src, loc)
                plots.collect(a, p, src, loc)
                snap["table_regions"] += pdf_rows(a, src, loc, p)
            except Exception as e:
                a.warn(f"{loc} 解析部分图表失败，{e}")
            try:
                for j, meta in enumerate(p.get_image_info(xrefs=True)):
                    if (
                        min(meta["width"], meta["height"]) < 72
                        or min(
                            abs(meta["bbox"][i + 2] - meta["bbox"][i]) for i in (0, 1)
                        )
                        < 18
                    ):
                        continue
                    if meta["width"] * meta["height"] > 24000000:
                        a.warn(loc + " 有图片超过 2400 万像素，跳过。")
                        continue
                    ref = meta.get("xref")
                    if not ref:
                        a.counts["images_unread"] += 1
                        continue
                    if len(a.images) >= 200:
                        a.warn("图片存储已达 200 张，余图未核查。")
                        break
                    data = doc.extract_image(ref)
                    if data:
                        image(a, src, f"{loc}，位图 {j + 1}，对象 {ref}", data["image"])
            except Exception as e:
                a.warn(f"{loc} 位图提取不完整，{e}")
        snap["lines"] = len(a.curves) - before
        snap["pages_with_text"] = textpages
        if textpages < len(snap["pages_read"]):
            a.warn(src + " 部分页缺少可读文本，未做 OCR。")
        if not snap["lines"]:
            a.warn(src + " 未提取到合格的矢量折线，扫描图、散点和贝塞尔曲线需另查。")
        if not snap["table_regions"]:
            a.warn(src + " 未稳定识别表格区域。如有表格，请提供原始 CSV 或人工核对。")
        if a.args.pages:
            a.warn(src + " 只检查指定页，未核查全文。")


def text_tables(a, src, txt):
    for k, t in enumerate(
        re.finditer(r"\\begin\{tabular\*?\}(.*?)\\end\{tabular\*?\}", txt, re.S)
    ):
        rows = []
        for s in t[1].split(r"\\"):
            s = re.sub(
                r"\\(?:toprule|hline|bottomrule|midrule|centering)|\\label\{[^}]+\}",
                "",
                s,
            )
            if "&" in s:
                rows.append([q.strip() for q in s.split("&")])
        if len(rows) >= 2:
            rows[0][0] = re.sub(r"^\s*\{[^{}]+\}\s*", "", rows[0][0])
            notes = (
                txt[t.end() : t.end() + 400]
                .split(r"\end{table}")[0]
                .split(r"\begin{table}")[0]
            )
            analyse(a, src, src + f"，LaTeX 表 {k + 1}", rows, "latex", notes=notes)
    for k, m in enumerate(
        re.finditer(r"(?m)(?:^[ \t]*\|.+\|[ \t]*\r?(?:\n|$)){3,}", txt)
    ):
        r = [
            [s.strip() for s in line.strip()[1:-1].split("|")]
            for line in m[0].strip().splitlines()
        ]
        if all(re.fullmatch(":?-+:?", s) for s in r[1]):
            notes = txt[m.end() : m.end() + 350].split("\n\n")[0].split("|")[0]
            analyse(
                a, src, src + f"，Markdown 表 {k + 1}", r[:1] + r[2:], "md", notes=notes
            )


def office(a, src, f):
    with zipfile.ZipFile(f) as z:
        if sum(i.file_size for i in z.infolist()) > 200_000_000:
            raise ValueError("解压总量超过 200 MB")
        if f.suffix.lower() == ".docx":
            xml = ET.fromstring(z.read("word/document.xml"))

            def tx(node):
                return "".join(q.text or "" for q in node.iterfind(".//{*}t"))

            t = "\n".join(tx(t) for t in xml.iterfind(".//{*}p"))
            read_text(a, src, src, t)
            for j, tab in enumerate(xml.iterfind(".//{*}tbl")):
                rows = [
                    [tx(c) for c in tr.iterfind("./{*}tc")]
                    for tr in tab.iterfind("./{*}tr")
                ]
                analyse(a, src, src + f"，Word 表 {j + 1}", rows, "docx")
            for k in z.namelist():
                if k.startswith("word/media/") and k.lower().endswith(
                    (".jpg", ".png", ".jpeg", ".bmp", ".tif")
                ):
                    image(a, src, src + " " + k, z.read(k))
            return
    import openpyxl

    wb = openpyxl.load_workbook(f, data_only=True, read_only=True, keep_links=False)
    try:
        for sh in wb:
            if (sh.max_row or 0) * (sh.max_column or 0) > 2000000:
                a.warn(src + " 工作表过大，跳过 " + sh.title)
                continue
            rows = [
                ["" if x is None else str(x) for x in r]
                for r in sh.iter_rows(values_only=True)
            ]
            analyse(a, src, src + "/" + sh.title, rows)
        a.warn(
            src
            + " 读取 Excel 缓存值，未执行公式。缺少缓存的单元格可能为空，显示精度需核对。"
        )
    finally:
        wb.close()


def read(a, src, f, role):
    ext = f.suffix.lower()
    if role == "project" or (
        ext in (".py", ".toml", ".yaml", ".yml") and role != "reference"
    ):
        txt = f.read_text(encoding="utf-8-sig")
        a.code_files[src] = (ext, txt)
        if ext == ".py":
            inspect_code(a, src, txt)
        return
    if ext == ".pdf":
        pdf(a, src, f)
        return
    if ext in (".docx", ".xlsx"):
        office(a, src, f)
        return
    if ext in (".mp4", ".mov", ".webm", ".avi", ".mkv"):
        a.counts["video_files"] += 1
        return
    if ext in (".jpg", ".png", ".bmp", ".jpeg", ".webp", ".tiff", ".tif"):
        image(a, src, src, f.read_bytes())
        return
    if ext not in (
        ".csv",
        ".tsv",
        ".txt",
        ".md",
        ".tex",
        ".bib",
        ".json",
        ".jsonl",
        ".py",
        ".ipynb",
        ".log",
    ):
        raise ValueError("不支持此格式，仅计算了文件摘要")
    txt = f.read_text(encoding="utf-8-sig")
    if ext in (".csv", ".tsv"):
        reader = csv.reader(io.StringIO(txt), delimiter="\t" if ext == ".tsv" else ",")
        rows = []
        idx = []
        for r in reader:
            if any(v.strip() for v in r):
                rows.append(r)
                idx.append(reader.line_num)
        if rows and any(len(r) != len(rows[0]) for r in rows):
            a.warn(src + " 列数不齐，按首行列数截断或补空。")
        analyse(
            a,
            src,
            src,
            rows,
            kind="raw" if role == "raw" else "table",
            linenos=idx[1:],
            strict=role == "curve",
        )
        return
    if ext == ".py":
        inspect_code(a, src, txt)
        return
    if ext == ".ipynb":
        for j, c in enumerate(json.loads(txt).get("cells", []), 1):
            if c.get("cell_type") == "code":
                inspect_code(a, src + f"，单元格 {j}", "".join(c.get("source", [])))
        return
    if ext in (".json", ".jsonl"):
        obj = (
            json.loads(txt)
            if ext == ".json"
            else [json.loads(s) for s in txt.splitlines() if s.strip()]
        )
        if isinstance(obj, dict):
            obj = obj.get("records", [obj])
        if (
            not obj
            or not isinstance(obj, list)
            or not all(isinstance(x, dict) for x in obj)
        ):
            raise ValueError("需要 JSON 对象记录列表")
        headers = list(dict.fromkeys(k for r in obj for k in r))
        analyse(a, src, src, [headers] + [[r.get(k, "") for k in headers] for r in obj])
        return
    read_text(a, src, src, txt)
    text_tables(a, src, txt)
    if ext == ".log":
        a.warn(src + " 只做文本检查。核对每次运行需提供结构化日志。")
