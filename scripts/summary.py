"""Assemble the course report from the individual labs and saved measurements."""
import csv
import json
import re
from html import escape
from pathlib import Path


def table(title, header, rows):
    def row(values, tag="td"):
        cells = "".join(f"<{tag}>{escape(v)}</{tag}>" for v in values)
        return f"<tr>{cells}</tr>"

    return (f"<table><caption>{title}</caption>{row(header, 'th')}"
            + "".join(row(r) for r in rows) + "</table>")


def query_tables():
    runs = json.loads(Path("results/queries.json").read_text())["runs"]
    counts = table(
        "Таблица 16. Количество найденных статей",
        ("Запрос", "Булев поиск", "TF-IDF"),
        ((q, format(runs["boolean"][q]["count"], ",").replace(",", " "),
          format(hit["count"], ",").replace(",", " "))
         for q, hit in runs["rank"].items()),
    )
    scores = {}
    with Path("results/quality.tsv").open() as src:
        for record in csv.DictReader(src, delimiter="\t"):
            if record["mode"] in ("exact", "rank"):
                value = float(record["P@5"])
                scores.setdefault(record["query"], {})[record["mode"]] = (
                    f"{value:.3f}".replace(".", ",")
                )
    return counts, table(
        "Таблица 17. Точность P@5 при ранжировании",
        ("Запрос", "Без стемминга", "Со стеммингом"),
        (("Среднее" if q == "MEAN" else q, row["exact"], row["rank"])
         for q, row in scores.items()),
    )


CAPTIONS = {
    "01": "2. Размеры отобранных документов",
    "02": "4. Объём страниц и извлечённого текста",
    "03": "6. Время токенизации и длина токена в символах",
    "04": "8. Размер словаря и средние показатели качества",
    "07": "10. Структура индексного файла",
    "08": "12. Булев поиск по полному корпусу",
    "11": "13. Размер блоков и время чтения по группам термов",
    "13": "14. Средние значения по восьми запросам",
    "17": "15. Протокол автоматических проверок",
}
SECTIONS = {
    "Задание": "task", "Метод и ход работы": "method", "Формат IR26": "format",
    "План проверки": "test", "Результаты": "results", "Выводы": "end",
}


def summary(titles, name, group, date):
    values = {"name": escape(name), "group": escape(group), "date": escape(date)}
    values["counts"], values["scores"] = query_tables()
    toc = []
    for num, title in titles.items():
        label = f"ЛР {int(num)}."
        toc.append(f'<a href="#lab{num}"><span class="toc-n">{label}</span>{title}</a>')
        values[f"{num}.title"] = f"<h1>{label} {title}</h1>"
        text = Path(f"reports/{num}.html").read_text()
        if num == "05":
            svg = Path("results/zipf.svg").read_text()
            text = text.replace("{{ZIPF}}", f"<figure>{svg}<figcaption>"
                                "Рисунок 1. Частоты термов и закон Ципфа"
                                "</figcaption></figure>")
        else:
            style = ' class="left"' if num in ("07", "17") else ""
            text = text.replace("<table>", f"<table{style}><caption>Таблица "
                                f"{CAPTIONS[num]}</caption>")
        for heading, content in re.findall(r"<h2>(.*?)</h2>(.*?)(?=<h2>|\Z)", text, re.S):
            key = SECTIONS[heading]
            if key == "test":
                heading = "План тестирования"
            values[f"{num}.{key}"] = f"<h2>{heading}</h2>\n{content.strip()}"

    values["contents"] = "\n  ".join(toc)
    source = Path("reports/summary.html").read_text()
    source = re.sub(r"{{([\w.]+)}}", lambda m: values[m[1]], source)
    for num in titles:
        start = source.index(f'<section id="lab{num}"')
        end = source.index("</section>", start)
        indices = iter(range(1, 100))
        section = re.sub("<h2>", lambda _: f"<h2>{int(num)}.{next(indices)} ",
                         source[start:end])
        source = source[:start] + section + source[end:]
    return source
