"""Локальная форма поиска по индексу медицинских исследований."""

import argparse
import subprocess
import threading
from contextlib import contextmanager
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlencode, urlsplit

PAGE_SIZE = 50

STYLE = """
* {box-sizing:border-box}
body {margin:0 auto;padding:clamp(24px,6vw,72px) 20px;max-width:860px;
      font:16px/1.5 system-ui,sans-serif;color:#142d3e;background:#f7fafb}
h1 {font-size:clamp(25px,4.4vw,36px);line-height:1.15;letter-spacing:-.03em}
form {background:white;border:1px solid #d5e0e5;border-radius:16px;padding:20px}
.row,nav {display:flex;align-items:center;gap:12px;flex-wrap:wrap}
input,button {font:inherit;accent-color:#007067}
input[type=search] {flex:1;min-width:9em;border:1px solid #aebfc8;border-radius:9px;padding:11px}
button {padding:12px 24px;border:0;border-radius:9px;color:white;background:#00675e;cursor:pointer}
button:hover {background:#004b45}
label {margin:12px 14px 0 0;display:inline-block}
p,small,li::marker {color:#465f70}
code {color:#163d50;background:#e6f0f3;padding:2px 5px;border-radius:4px}
a {color:#00675e;text-underline-offset:3px}
a:hover {color:#003c36}
ol {padding-left:2.6em}
li {padding:13px 0;border-top:1px solid #d5e0e5;overflow-wrap:anywhere}
li a {font-weight:550}
small {display:block;margin-top:3px}
nav {justify-content:space-between;margin-top:22px}
[role=alert] {color:#993c22}
"""


class BadQuery(Exception):
    pass


def search(server, query, mode, offset):
    # Read through the blank line even for a rejected query. Otherwise the
    # next request would see the previous response's end marker.
    proc = server.engine
    with server.lock:
        proc.stdin.write(f"{offset}\t{mode}\t{query}\n")
        proc.stdin.flush()
        header = proc.stdout.readline().rstrip("\n").split("\t")
        rows = []
        for line in proc.stdout:
            if line == "\n":
                break
            rows.append(line.rstrip("\n").split("\t"))
        else:
            raise OSError("search process stopped")
    if header[0] == "ERROR":
        raise BadQuery("Ошибка в запросе. Проверьте скобки и операторы.")
    if header[0] != "OK" or len(header) != 3:
        raise OSError("invalid response")
    return int(header[1]), int(header[2]), rows


def link(query, mode, page, label):
    args = urlencode({"q": query, "mode": mode, "page": page})
    return f'<a href="/?{escape(args)}">{escape(label)}</a>'


def result_title(title, url):
    text = escape(title or url)
    try:
        parts = urlsplit(url)
        if parts.scheme in ("https", "http") and parts.hostname and parts.username is None:
            return f'<a href="{escape(url)}">{text}</a>'
    except ValueError:
        pass
    return text


def results(server, query, mode, page):
    offset = (page - 1) * PAGE_SIZE
    total, micros, rows = search(server, query, mode, offset)
    if not total:
        return "<p>Ничего не найдено. Попробуйте другое написание или уберите часть условий.</p>"
    if offset >= total:
        return "<p>Страница за пределами выдачи.</p>" + link(query, mode, 1, "К началу выдачи")
    content = [f"<p>Найдено документов — {total} · Время поиска — {micros/1000:.2f} мс</p>",
               f'<ol start="{offset + 1}">']
    for doc_id, score, title, url in rows:
        info = f"Документ № {int(doc_id)}"
        if mode == "r":
            info += f" · TF-IDF {float(score):.4f}"
        content.append(f"<li>{result_title(title, url)}<small>{info}</small></li>")
    content.append("</ol><nav>")
    if page > 1:
        content.append(link(query, mode, page - 1, "← Назад"))
    content.append(f"Страница {page} из {(total + PAGE_SIZE - 1) // PAGE_SIZE}")
    if offset + PAGE_SIZE < total:
        content.append(link(query, mode, page + 1, "Далее →"))
    return "".join(content) + "</nav>"


def document(query, mode, content):
    return f"""<!doctype html>
<html lang="ru"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Поиск по медицинским исследованиям</title><style>{STYLE}</style></head>
<body><main>
<h1>Поиск по медицинским исследованиям</h1>
<form role="search" action="/" method="get">
  <div class="row"><input type="search" name="q" value="{escape(query)}" aria-label="Запрос"
    placeholder="Например, diabetes insulin" required maxlength="512">
    <button>Найти</button></div>
  <label><input type="radio" name="mode" value="r" {'checked' if mode == 'r' else ''}> По релевантности (TF-IDF)</label>
  <label><input type="radio" name="mode" value="b" {'checked' if mode == 'b' else ''}> Булев поиск</label>
</form>
<p>В булевом режиме пробел означает «и». В режиме TF-IDF достаточно одного слова.
Для точных условий используйте <code>&amp;&amp;</code> (и), <code>||</code> (или),
<code>!</code> (не) и скобки.</p>
{content}
</main></body></html>""".encode()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        # Medical queries should not end up in the HTTP access log.
        pass

    def do_GET(self):
        path, _, params = self.path.partition("?")
        if path != "/":
            self.send_error(404)
            return
        args = parse_qs(params, keep_blank_values=True)
        query = args.get("q", [""])[0]
        mode = args.get("mode", ["r"])[0]
        page = args.get("page", ["1"])[0]
        status = 200
        try:
            if mode not in ("r", "b") or not (page.isascii() and page.isdigit()
                                               and len(page) <= 8 and int(page) > 0):
                raise BadQuery("Проверьте режим поиска и номер страницы.")
            if len(query) > 512 or any(ord(c) < 32 for c in query):
                query = ""
                raise BadQuery("Введите до 512 символов в одну строку.")
            if query.strip():
                content = results(self.server, query.strip(), mode, int(page))
            else:
                content = "<p>Примеры запросов</p>" + " · ".join(
                    link(text, mode, 1, text) for text in
                    ("diabetes insulin", "asthma && children", "(stroke || thrombosis) !mice"))
        except BadQuery as error:
            status, content = 400, f'<p role="alert">{escape(str(error))}</p>'
        except (OSError, ValueError):
            status, content = 503, '<p role="alert">Поиск временно недоступен. Проверьте индекс.</p>'
        data = document(query, mode, content)
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy",
                         "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(data)


@contextmanager
def open_server(binary, index, port):
    with ThreadingHTTPServer(("127.0.0.1", port), Handler) as server:
        with subprocess.Popen([binary, "search", index, "--interactive"],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, encoding="utf-8") as engine:
            server.lock = threading.Lock()
            server.engine = engine
            yield server


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("index")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--bin", default="build/ir")
    args = parser.parse_args()
    try:
        with open_server(args.bin, args.index, args.port) as server:
            print(f"http://127.0.0.1:{server.server_port}/", flush=True)
            server.serve_forever()
    except KeyboardInterrupt:
        pass
    except OSError as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
