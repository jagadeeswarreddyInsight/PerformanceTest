"""Writes a page from an HTML template: shared CSS (report_theme.css) + data as JSON."""
import json, os

HERE = os.path.dirname(os.path.abspath(__file__))


def write_page(template, out, data):
    page = open(os.path.join(HERE, template), encoding="utf-8").read()
    page = page.replace("/*__THEME__*/", open(os.path.join(HERE, "report_theme.css"), encoding="utf-8").read())
    page = page.replace("__DATA__", json.dumps(data, ensure_ascii=False).replace("</", "<\\/"))
    open(out, "w", encoding="utf-8").write(page)
