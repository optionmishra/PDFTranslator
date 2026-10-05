"""The batch padding token must never survive into a translation.

The sentinel is appended so the model never treats the real last line as the
end of the response. Small models sometimes copy it straight back as a value;
when that happens the token gets stamped onto the rendered page and stored in
the disk cache, where the repair pass will never look again. Such a value has
to be reported as missing so the per-line fallback takes over.

Run: .venv/bin/python -m unittest discover tests
"""

import tempfile
import unittest

from pdftranslator.translate import _SENTINEL, Translator

LINES = ["one", "two"]


def translator(batch_reply: str, single_reply: str = "ठीक है") -> Translator:
    """A Translator whose API calls are canned.

    The batch prompt carries the sentinel, the per-line prompt does not, so one
    reply covers the batch call and the other any fallback that follows it.
    """

    def fake_complete(messages: list[dict]) -> str:
        return batch_reply if _SENTINEL in messages[-1]["content"] else single_reply

    t = Translator(model="test/model", target_lang="Hindi", cache_dir=tempfile.mkdtemp())
    t._complete = fake_complete
    t.max_attempts = 1
    return t


class SentinelEchoTest(unittest.TestCase):
    def translate(self, t: Translator) -> list[str]:
        self.addCleanup(t.close)
        return t.translate_page(LINES)

    def test_sentinel_returned_as_a_value_is_replaced(self) -> None:
        result = self.translate(translator('{"0": "पहला", "1": "%s"}' % _SENTINEL))
        self.assertEqual(result, ["पहला", "ठीक है"])

    def test_sentinel_absorbed_into_a_longer_value_is_replaced(self) -> None:
        poisoned = "फिर %s आगे" % _SENTINEL
        result = self.translate(translator('{"0": "पहला", "1": "%s"}' % poisoned))
        self.assertEqual(result, ["पहला", "ठीक है"])

    def test_clean_batch_is_untouched(self) -> None:
        result = self.translate(translator('{"0": "पहला", "1": "दूसरा"}'))
        self.assertEqual(result, ["पहला", "दूसरा"])


if __name__ == "__main__":
    unittest.main()