"""T-288 P0-2 / P0-3: snapshot freshness, dormant tech blogs, honest health counts."""
from types import SimpleNamespace

import pytest

from src import feed_fetcher
from src.feed_fetcher import summarize_all_sources, summarize_source_health
from src.snapshot_loader import snapshot_freshness


def _row(tab, status='ok', age=None, name='n'):
    return {'tab': tab, 'category': 'c', 'source_name': name, 'url': 'u', 'type': 'rss', 'status': status,
            'fetched_count': 5, 'error': None, 'newest_published': None, 'newest_age_hours': age}


@pytest.mark.parametrize('age, expect', [
    (None, 'unknown'), (2, 'fresh'), (36, 'fresh'), (36.1, 'stale'), (168, 'stale'), (168.1, 'expired'),
])
def test_snapshot_freshness_levels(age, expect):
    assert snapshot_freshness(age) == expect


def test_snapshot_tabs_use_snapshot_age_not_post_age():
    stats = [_row('dcard_hot', 'ok_snapshot', age=1, name='Dcard'),
             _row('ptt_hot', 'ok_snapshot', age=1, name='PTT stale'),
             _row('ptt_hot', 'ok_snapshot', age=900, name='PTT fresh')]
    h = summarize_all_sources(stats, snapshot_ages={'dcard_hot': 720, 'ptt_hot': 40})
    health = {r['source_name']: r['health'] for r in h['sources']}
    assert health == {'Dcard': 'expired', 'PTT stale': 'stale', 'PTT fresh': 'stale'}
    assert h['expired_sources'] == 1
    assert h['stale_sources'] == 3          # expired is a kind of stale
    assert {p['source_name'] for p in h['problem_sources']} == {'Dcard', 'PTT stale', 'PTT fresh'}


def test_fresh_snapshot_is_ok():
    h = summarize_all_sources([_row('ptt_hot', 'ok_snapshot', name='PTT')], snapshot_ages={'ptt_hot': 3})
    assert h['sources'][0]['health'] == 'ok'
    assert h['problem_sources'] == []


def test_dormant_tech_blog_is_listed_but_not_a_problem():
    stats = [_row('tech_blogs', age=24 * 811, name='Keygen'), _row('tech_blogs', age=24 * 60, name='matklad')]
    h = summarize_all_sources(stats)
    assert {r['source_name']: r['health'] for r in h['sources']} == {'Keygen': 'dormant', 'matklad': 'ok'}
    assert h['dormant_sources'] == 1
    assert h['ok_sources'] == 2             # dormant still counts as ok
    assert h['problem_sources'] == []
    assert [d['source_name'] for d in h['dormant']] == ['Keygen']
    assert h['dormant_after_days'] == 90


def test_buckets_still_sum_to_total():
    stats = [_row('zh_news', age=2), _row('tech_blogs', age=24 * 200), _row('dcard_hot', 'ok_snapshot'),
             _row('en_news', 'failed'), _row('ja_news', 'empty')]
    h = summarize_all_sources(stats, snapshot_ages={'dcard_hot': 500})
    assert h['ok_sources'] + h['stale_sources'] + h['empty_sources'] + h['failed_sources'] == h['total_sources']


def test_source_health_feeds_snapshot_ages_from_last_run(monkeypatch):
    monkeypatch.setattr(feed_fetcher, 'LAST_SNAPSHOT_META', {'age_hours': 720.0})
    monkeypatch.setattr(feed_fetcher, 'LAST_PTT_SNAPSHOT_META', {})
    h = summarize_source_health([_row('dcard_hot', 'ok_snapshot', name='Dcard'), _row('ptt_hot', 'ok', name='PTT')])
    health = {r['source_name']: r['health'] for r in h['all']['sources']}
    assert health == {'Dcard': 'expired', 'PTT': 'ok'}   # PTT fetched live: no snapshot age


# --- web rendering -------------------------------------------------------------------------

def _render(dcard_meta, ptt_meta=None):
    from src.renderer_web import render_web
    return render_web({}, date_str='d', snapshot_meta=dcard_meta, ptt_snapshot_meta=ptt_meta or {})


def test_stale_snapshot_tab_title_shows_date_and_pause():
    html = _render({'collected_at': '2026-10-30T07:30:00+08:00', 'age_hours': 40.0, 'total_posts': 32})
    assert 'id="tab-dcard-hot"' in html
    assert '資料日期 10/30，暫停更新' in html


def test_expired_snapshot_tab_is_hidden():
    html = _render({'collected_at': '2026-10-30T07:30:00+08:00', 'age_hours': 720.0, 'total_posts': 32})
    assert 'id="tab-dcard-hot"' not in html
    assert 'id="tab-ptt-hot"' in html


def test_fresh_and_live_tabs_have_plain_titles():
    html = _render({'collected_at': '2026-11-29T07:30:00+08:00', 'age_hours': 2.0}, ptt_meta={})
    assert '>Dcard 熱門</button>' in html
    assert '>PTT 熱門</button>' in html
    assert '暫停更新' not in html


def test_snapshot_notice_turns_stale_after_36_hours():
    from src.renderer_web import render_snapshot_notice
    html = render_snapshot_notice({'collected_at': '2026-11-27T07:30:00+08:00', 'age_hours': 40.0}, 3)
    assert 'snapshot-notice--stale' in html


# --- main.py reporting ---------------------------------------------------------------------

def test_tech_blogs_log_line_uses_real_count():
    from src.main import tech_blogs_loaded_message
    tab = SimpleNamespace(sources=[{}] * 16)
    assert tech_blogs_loaded_message(tab) == 'Loaded tech_blogs config (16 sources)'


def test_run_summary_uses_full_source_health():
    from src.main import run_summary_source_health
    full = {'total_sources': 67}
    assert run_summary_source_health({'total_sources': 16, 'all': full}) is full
