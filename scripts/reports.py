"""Render editable, standalone HTML and A4 PDF from the measured report drafts."""
import argparse
from html import escape
from pathlib import Path
from weasyprint import HTML

from summary import summary

TITLES = {
    "01": "Добыча корпуса документов",
    "02": "Поисковый робот",
    "03": "Токенизация",
    "04": "Стемминг",
    "05": "Закон Ципфа",
    "07": "Булев индекс",
    "08": "Булев поиск",
    "11": "Сжатие индекса",
    "13": "Ранжирование TF-IDF",
    "17": "Модульные тесты",
}
CSS = """
@page {
    size: A4; margin: 16mm 18mm 18mm;
    @bottom-left {content: "МАИ     /     Информационный поиск"; color:#506574; font:9pt 'DejaVu Sans'}
    @bottom-right {content: counter(page); color:#506574; font:9pt 'DejaVu Sans'}
}
* {box-sizing:border-box}
body {font:10.1pt/1.36 'DejaVu Sans',sans-serif; color:#192f3e; margin:0}
header, article {break-before:page}
header {display:flex; flex-direction:column; height:254mm; padding:6mm 0 2mm}
.brand {color:#185667;font-size:12pt;font-weight:bold;max-width:145mm;}
.course {margin:8px 0;color:#526777;font-size:11pt}
.centre {margin:34mm 0 30mm}
.kind {color:#007165;font-size:13pt;letter-spacing:1px;font-weight:bold}
h1 {font-size:30pt;line-height:1.16;max-width:155mm;letter-spacing:-.4pt;margin:5mm 0 7mm}
.rule {height:4px;width:40mm;background:#007165}
.who {margin:0 0 23mm 65mm}
.who div {display:flex;border-bottom:1px solid #d5e0e5;padding:2.5mm 0}
.who span {width:39mm;color:#526777}
.note {font-size:9pt;line-height:1.45;color:#526777}
.city {font-weight:bold;font-size:11pt;margin-top:5mm}
.kicker {font-size:10pt; font-weight:bold; color:#007165;padding-bottom:2.5mm;border-bottom:2px solid #007165}
h2 {font-size:12pt;line-height:1.15;color:#124c5f;margin:3.3mm 0 1.3mm;break-after:avoid}
p {margin:0 0 1.7mm;orphans:2;widows:2}
a {color:#005e63;text-decoration:underline}
table {border-collapse:collapse; width:100%;margin:2.5mm 0; font-size:9.25pt;line-height:1.3;break-inside:avoid}
th,td {padding:1.55mm 2mm; text-align:left; vertical-align:top; border-bottom:.6pt solid #ccdbde}
th {background:#164f60;color:white}
tr:nth-child(odd) td {background:#f1f6f7}
code {font:9.5pt 'DejaVu Sans Mono',monospace}
.formula {font-size:11pt; text-align:center; padding:2.6mm; background:#edf5f5}
svg {display:block;width:94%;height:auto;margin:2.2mm auto}
.long {font-size:9.6pt;line-height:1.3}
.long table {font-size:9pt}
@media screen {
    body {background:#e8eff2;margin:auto;padding:16px}
    article,header {width:min(100%,210mm);height:auto;min-height:278mm;background:white;margin:16px auto;padding:16mm 18mm}
    svg {max-width:100%}
}
"""


def lab(n, title, name, group):
    text = Path(f"reports/{n}.html").read_text()
    if "{{ZIPF}}" in text:
        text = text.replace("{{ZIPF}}", Path("results/zipf.svg").read_text())
    return f"""
<header>
<div class="brand">Московский авиационный институт<br>(национальный исследовательский университет)</div>
<div class="course">Курс «Информационный поиск»</div>
<div class="centre"><div class="kind">ЛАБОРАТОРНАЯ РАБОТА № {int(n)}</div>
<h1>{title}</h1><div class="rule"></div></div>
<div class="who">
<div><span>Студент</span>{escape(name)}</div>
<div><span>Группа</span>{escape(group)}</div>
<div><span>Дата сдачи</span></div>
<div><span>Оценка</span></div>
<div><span>Подпись</span></div>
</div>
<div class="note">Материалы для самостоятельной проверки и подготовки к защите.<br>
Код, разметка и текст отчёта подготовлены с помощью ИИ.</div>
<div class="city">Москва, 2026</div>
</header>
<article class="{'long' if n in ('07', '11') else ''}">
<div class="kicker">ЛР {n} &nbsp; / &nbsp; {title}</div>
{text}
</article>"""


def render(filename, title, body, css=CSS):
    source = f'<!doctype html><html lang="ru"><meta charset="utf-8"><title>{title}</title><style>{css}</style><body>{body}</body></html>'
    Path(f"output/html/{filename}.html").write_text(source)
    doc = HTML(string=source).render()
    doc.write_pdf(f"output/pdf/{filename}.pdf")
    print(filename, len(doc.pages), "pages")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--name", default="Далгат Ибрагимов")
    parser.add_argument("--group", default="")
    parser.add_argument("--date", default="", help="Date printed on the summary cover")
    args = parser.parse_args()
    for folder in ("output/html", "output/pdf"):
        Path(folder).mkdir(exist_ok=True, parents=True)
    for n, title in TITLES.items():
        render(f"lab-{n}", title, lab(n, title, args.name, args.group))
    render("MAI-IR", "Информационный поиск по медицинским статьям",
           summary(TITLES, args.name, args.group, args.date),
           Path("reports/summary.css").read_text())
