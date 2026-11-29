from utils import linksig


def test_sign_verify():
    sig = linksig.sign("s3cret", 42, 1000)
    assert linksig.verify("s3cret", 42, 1000, sig, now=1030)
    assert not linksig.verify("s3cret", 42, 1000, sig, now=1100)     # too old
    assert not linksig.verify("s3cret", 43, 1000, sig, now=1000)     # other uid
    assert not linksig.verify("other", 42, 1000, sig, now=1000)
    assert not linksig.verify("", 42, 1000, sig, now=1000)
