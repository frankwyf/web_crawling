from web_crawling import core

INDEX = {
    'red': [
        dict(Page=0, URL='https://example.test/0', Frequency=2, Positions=[0, 3], Links=2),
        dict(Page=1, URL='https://example.test/1', Frequency=1, Positions=[1], Links=0),
    ],
    'blue': [
        dict(Page=0, URL='https://example.test/0', Frequency=2, Positions=[1, 4], Links=2),
        dict(Page=2, URL='https://example.test/2', Frequency=1, Positions=[0], Links=1),
    ],
    'green': [
        dict(Page=0, URL='https://example.test/0', Frequency=2, Positions=[2, 5], Links=2),
        dict(Page=1, URL='https://example.test/1', Frequency=1, Positions=[4], Links=0),
    ],
}


def test_search_ranking_buckets_and_missing_terms(capsys):
    assert core.search_query('', INDEX)['type'] == 'empty'
    assert core.search_query('red', INDEX)['ranked_pages'][0][0] == 0
    result = core.search_query('red blue green', INDEX)
    assert [row[0] for row in result['phrase_result']] == [0]
    assert result['any_order_result'] == []
    assert any(row[0] == 1 for row in result['each_query_result'])
    missing = core.search_query('red missing', INDEX)
    assert missing['each_query_result']
    for query in ('red', 'missing', 'red blue green', 'missing red', 'red missing'):
        core.find_pages(query, INDEX)
    assert 'Pages containing phrase' in capsys.readouterr().out


def test_print_index_handles_existing_empty_and_missing(capsys):
    core.print_index('RED', INDEX)
    core.print_index('empty', {'empty': []})
    core.print_index('missing', INDEX)
    output = capsys.readouterr().out
    assert 'Pages containing' in output and 'No pages found' in output and 'not found' in output


def test_rank_cases_and_order():
    rows = {(0, 'a', 2, 4), (1, 'b', 1, 0)}
    assert core.page_rank(rows, 0)[0][0] == 0
    positions = {(0, 'a', 2, (0, 1), 4), (1, 'b', 1, (3,), 0)}
    assert core.page_rank(positions, 1)[0][0] == 0
    words = {(0, 'a', 2, 4, 'red'), (1, 'b', 1, 0, 'blue')}
    ranked = core.page_rank(words, 2)
    assert sorted(ranked, key=lambda row: core.each_word_rank(row, ['red', 'blue']))[0][0] == 0


def test_phrase_requires_all_words_and_preserves_start_positions():
    index = {
        'a': [dict(Page=0, URL='https://example.test', Frequency=3, Positions=[0, 3, 6], Links=0)],
        'b': [dict(Page=0, URL='https://example.test', Frequency=2, Positions=[1, 4], Links=0)],
        'c': [dict(Page=0, URL='https://example.test', Frequency=1, Positions=[5], Links=0)],
    }
    result = core.search_query('a b c', index)
    assert result['phrase_result'][0][2:4] == (1, (3,))
    assert core.search_query('a absent c', index)['phrase_result'] == []
    assert core.search_query('a b a', index)['any_order_result']
    assert not core.search_query('a a a a', index)['any_order_result']
    assert core.search_query('absent a', index)['phrase_result'] == []


def test_rank_matches_reference_for_all_cases():
    import pytest

    for case in (0, 1, 2):
        if case == 0:
            rows = {(0, 'a', 3, 2), (1, 'b', 1, 4), (2, 'c', 2, 0)}
        elif case == 1:
            rows = {(0, 'a', 3, (0, 1), 2), (1, 'b', 1, (1,), 4), (2, 'c', 2, (2,), 0)}
        else:
            rows = {(0, 'a', 3, 2, 'red'), (0, 'a', 1, 2, 'blue'), (1, 'b', 1, 4, 'red')}
        ranked = core.page_rank(rows, case)
        for row in ranked:
            expected = sum(1 / (len(rows) * max(other[4 if case == 1 else 3], 1))
                           for other in rows if other[0] != row[0])
            assert row[4 if case == 1 else 3] == pytest.approx(expected)
        assert len(ranked) == len(rows)
    assert core.page_rank(set(), 0) == []
    assert core.page_rank(set(), 2) == set()
