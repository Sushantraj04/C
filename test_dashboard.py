from html.parser import HTMLParser

import briefing


class Redirect(HTMLParser):
    target = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'meta' and attrs.get('http-equiv') == 'refresh':
            self.target = attrs['content'].partition('url=')[2]


def test_old_dashboard_link_opens_snapshot():
    html = (briefing.ROOT/'dashboard.template.html').read_text(encoding='utf-8')
    redirect = Redirect()
    redirect.feed(html)
    assert redirect.target == 'dashboard.html'
    assert '__NEWS_DATA__' not in html


def test_export_embeds_data_and_escapes_html():
    html = briefing.page(dict(briefs=[],items=[dict(title='</script><script>bad()')]))
    assert '__NEWS_DATA__' not in html
    assert 'let data={' in html
    assert '</script><script>bad()' not in html
    assert 'Reload saved news' in html
