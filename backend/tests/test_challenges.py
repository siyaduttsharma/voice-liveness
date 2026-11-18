from app.challenges import (Challenge, extract_numbers, generate_challenge_set, score_answer)


def test_challenge_set_has_one_of_each_category_and_hides_answer():
    chs = generate_challenge_set(3)
    assert sorted(c.category for c in chs) == ["category", "math", "repeat"]
    for c in chs:
        assert "expected" not in c.public()


def test_number_parsing():
    assert extract_numbers("fourteen minus six is eight") == [14, 6, 8]
    assert extract_numbers("twenty one") == [21]
    assert extract_numbers("it's 12") == [12]
    assert extract_numbers("ate") == [8]


def test_math_scoring():
    ch = Challenge("x", "math", "What is 14 minus 6?", {"answer": 8, "a": 14, "b": 6, "op": "minus"})
    assert score_answer(ch, "eight") == 1.0
    assert score_answer(ch, "14 minus 6 equals 8.") == 1.0
    assert score_answer(ch, "um 9") == 0.2
    assert score_answer(ch, "yes this is the account holder") == 0.0


def test_repeat_scoring_is_fuzzy():
    ch = Challenge("x", "repeat", "", {"words": ["blue", "hammer", "seven"]})
    assert score_answer(ch, "blue hammer 7") == 1.0
    assert 0.8 < score_answer(ch, "blew hammer seven") < 1.0
    assert score_answer(ch, "hello there") == 0.0


def test_category_scoring():
    ch = Challenge("x", "category", "", {"category": "fruit", "letter": "m", "valid": ["mango", "melon"]})
    assert score_answer(ch, "mango") == 1.0
    assert score_answer(ch, "a fruit that starts with M is mango") == 1.0
    assert score_answer(ch, "banana") == 0.25
    assert score_answer(ch, "") == 0.0
