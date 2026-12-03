from utils.repwords import vote


def test_vote_keywords():
    for t in ("+", "+1", "Thanks", "thanks!", "  THANK YOU ", "👍"):
        assert vote(t) == 1, t
    for t in ("-", "-1", "noob", "Noob!"):
        assert vote(t) == -1, t
    for t in ("", "thanks for the help", "hello", "+5", "1"):
        assert vote(t) == 0, t
