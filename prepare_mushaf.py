#!/usr/bin/env python3
"""يحوّل تخطيط مصحف المدينة الملوّن إلى ملف واحد خفيف يقرؤه التطبيق.

الدخل:
  --layout       quran_pages.json (من حزمة KFGQPC_V4_layout)
  --surah-names  surah_name.json  (اختياري: رموز أسماء السور للخط الملوّن)
  --qcf4         مجلد 001.json…604.json (ربط الكلمات بالآيات)
  --fonts        مجلد خطوط الصفحات (لقراءة عدد لوحات الألوان)
الخرج:
  mushaf_pages.json : {"pages":[{"p":1,"lines":[...]}], "ayahPage":{"2:255":42,...}}
  mushaf_meta.json  : {"palettes":N,"colr":"v0|v1|none","verified":{...}}

أي بنية غير متوقعة تُوقف البناء برسالة واضحة تطبع شكل البيانات الفعلي، بدل أن ينتج مصحفاً مكسوراً بصمت.
"""
import argparse, json, os, sys


def die(msg, sample=None):
    print("::error::" + msg)
    if sample is not None:
        print("عيّنة من البيانات الفعلية:", json.dumps(sample, ensure_ascii=False)[:1500])
    sys.exit(1)


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def get_pages(layout):
    if isinstance(layout, dict):
        for k in ("pages", "data", "quran_pages"):
            if k in layout and isinstance(layout[k], list):
                return layout[k]
        vals = list(layout.values())
        if vals and all(isinstance(v, dict) for v in vals):
            return vals
        die("شكل quran_pages.json غير معروف", list(layout.items())[:2])
    if isinstance(layout, list):
        return layout
    die("شكل quran_pages.json غير معروف", layout)


def first(d, keys, default=None):
    for k in keys:
        if k in d and d[k] is not None:
            return d[k]
    return default


def glyphs_of(line):
    c = first(line, ("content", "text", "glyphs", "code"))
    if isinstance(c, list):
        c = "".join(str(x) for x in c)
    if not isinstance(c, str):
        return None
    return [ch for ch in c if not ch.isspace()]


def palettes_info(fonts_dir):
    try:
        from fontTools.ttLib import TTFont
    except Exception:
        return {"palettes": 1, "colr": "unknown"}
    p = os.path.join(fonts_dir, "p1.woff2")
    try:
        f = TTFont(p)
    except Exception as e:
        print("تنبيه: تعذّر فتح الخط لفحص الألوان:", e)
        return {"palettes": 1, "colr": "unknown"}
    n = len(f["CPAL"].palettes) if "CPAL" in f else 0
    colr = "none"
    if "COLR" in f:
        colr = "v%d" % f["COLR"].version
    if colr == "none":
        print("::warning::الخط p1.woff2 لا يحتوي جداول ألوان (COLR) — لن تظهر ألوان التجويد!")
    return {"palettes": max(n, 1), "colr": colr}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--layout", required=True)
    ap.add_argument("--surah-names")
    ap.add_argument("--qcf4", required=True)
    ap.add_argument("--fonts", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    pages_in = get_pages(load(a.layout))
    if len(pages_in) != 604:
        die("عدد صفحات التخطيط %d وليس 604" % len(pages_in), pages_in[:1])

    surah_glyph = {}
    if a.surah_names and os.path.exists(a.surah_names):
        sn = load(a.surah_names)
        if isinstance(sn, dict):
            surah_glyph = {str(k): v for k, v in sn.items() if isinstance(v, str)}
        elif isinstance(sn, list):
            for i, v in enumerate(sn, 1):
                if isinstance(v, str):
                    surah_glyph[str(i)] = v
                elif isinstance(v, dict):
                    num = first(v, ("id", "number", "surah", "surah_number"), i)
                    g = first(v, ("glyph", "code", "char", "text", "name"))
                    if isinstance(g, str):
                        surah_glyph[str(num)] = g

    out_pages, ayah_page = [], {}
    lines_total = lines_ok = lines_nomap = lines_alt = lines_approx = 0
    samples = []

    for idx, pg in enumerate(pages_in, 1):
        pno = int(first(pg, ("page_number", "page", "number"), idx))
        lines = first(pg, ("lines",))
        if not isinstance(lines, list):
            die("الصفحة %d بلا حقل lines" % pno, pg)
        q = load(os.path.join(a.qcf4, "%03d.json" % pno))
        qwords = {}
        for ql in q.get("lines", []):
            ws = [w for w in ql.get("words", []) if w.get("verse_key")]
            qwords[int(ql["line"])] = ws
            for w in ws:                       # صفحة كل آية من بيانات QCF4 مباشرة (لا تتأثر بتفاوت الأسطر)
                ayah_page.setdefault(w["verse_key"], pno)

        olines = []
        for ln in lines:
            n = int(first(ln, ("line_number", "line", "n")))
            t = str(first(ln, ("line_type", "type"), "ayah")).lower()
            centered = bool(first(ln, ("is_centered", "centered"), False))
            if "surah" in t or "name" in t or "header" in t:
                s = int(first(ln, ("surah_number", "surah", "sura"), 0))
                olines.append({"n": n, "t": "surah", "s": s, "g": surah_glyph.get(str(s))})
                continue
            if "bism" in t or "basm" in t:
                olines.append({"n": n, "t": "bism"})
                continue
            g = glyphs_of(ln)
            if g is None:
                die("سطر الآيات (صفحة %d سطر %d) بلا حقل محتوى يُعرف" % (pno, n), ln)
            lines_total += 1
            ws = qwords.get(n, [])
            keys = None
            if len(ws) == len(g):
                keys = [w["verse_key"] for w in ws]; lines_ok += 1
            else:
                # محاولة 2: بدون علامات نهاية الآية / الأرباع (قد تكون مدمجة في رمز الكلمة)
                for drop in (("end",), ("end", "quarter"), ("quarter",)):
                    ws2 = [w for w in ws if w.get("type") not in drop]
                    if len(ws2) == len(g):
                        keys = [w["verse_key"] for w in ws2]; lines_alt += 1
                        break
                if keys is None and ws:
                    # محاولة 3: ربط تقريبي بحسب الترتيب (يخطئ بكلمة واحدة على الأكثر عند حدود الآيات)
                    m = len(ws); L = len(g)
                    keys = [ws[min(m - 1, round(i * (m - 1) / max(L - 1, 1)))]["verse_key"] for i in range(L)]
                    lines_approx += 1
                    if len(samples) < 6:
                        samples.append({"page": pno, "line": n, "glyphs": L, "qcf4_words": m,
                                        "types": [w.get("type") for w in ws][:12]})
                elif keys is None:
                    lines_nomap += 1
                    if len(samples) < 6:
                        samples.append({"page": pno, "line": n, "glyphs": len(g), "qcf4_words": 0})
            olines.append({"n": n, "t": "ayah", "c": centered, "g": "".join(g), "k": keys})
        out_pages.append({"p": pno, "lines": olines})

    covered = lines_ok + lines_alt + lines_approx
    ratio = covered / max(lines_total, 1)
    print("أسطر الآيات: %d | مطابقة تامة: %d | مطابقة بعد استبعاد العلامات: %d | تقريبية: %d | بلا ربط: %d"
          % (lines_total, lines_ok, lines_alt, lines_approx, lines_nomap))
    for sm in samples:
        print("  عيّنة غير مطابقة:", json.dumps(sm, ensure_ascii=False))
    if ratio < 0.97:
        die("نسبة الأسطر المربوطة بالآيات %.1f%% منخفضة جداً." % (ratio * 100), samples)
    if lines_approx:
        print("::warning::%d سطراً رُبط تقريبياً (قد يخطئ اللمس بكلمة عند حدود الآيات)" % lines_approx)

    os.makedirs(a.out, exist_ok=True)
    with open(os.path.join(a.out, "mushaf_pages.json"), "w", encoding="utf-8") as f:
        json.dump({"pages": out_pages, "ayahPage": ayah_page}, f, ensure_ascii=False, separators=(",", ":"))
    meta = palettes_info(a.fonts)
    meta["verified"] = {"lines": lines_total, "exact": lines_ok, "alt": lines_alt, "approx": lines_approx}
    with open(os.path.join(a.out, "mushaf_meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f)
    print("meta:", meta)


if __name__ == "__main__":
    main()
