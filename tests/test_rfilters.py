from utils import rfilters as U


def test_parse():
    assert U.parse_args("hello Hi there") == ("hello", ["Hi there"])
    assert U.parse_args('"hey there" Hello %%% Hey') == ("hey there", ["Hello", "Hey"])
    assert U.parse_args('\n"filtername"\nReply 1\n%%%\nReply 2\n%%%\nReply 3') == ("filtername", ["Reply 1", "Reply 2", "Reply 3"])
    assert U.parse_args("kw") == ("kw", [])
    assert U.parse_args("") == ("", [])
    assert U.parse_args('"open') == ("", [])


def test_match_whole_words():
    assert U.matches("Oh HEY there friend", ["hey there", "he"]) == ["hey there"]
    assert U.matches("hello!", ["hello"]) == ["hello"]
    assert U.matches("shell", ["hell"]) == []
