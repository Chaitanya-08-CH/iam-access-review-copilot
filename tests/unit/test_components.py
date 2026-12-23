from app.templating import templates


def render(source: str, **values: str) -> str:
    template = templates.env.from_string('{% import "components.html" as c %}' + source)
    return template.render(**values)


def test_severity_is_written_as_text_not_only_colour() -> None:
    assert ">Critical</span>" in render('{{ c.severity("critical") }}')


def test_notice_escapes_its_text() -> None:
    html = render("{{ c.notice(text) }}", text="<script>alert(1)</script>")
    assert "<script>" not in html
    assert "&lt;script&gt;" in html
