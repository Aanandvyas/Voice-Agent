"""
agent/sentence_splitter.py: cuts the streamed reply into sentences.

The model sends its reply in tiny pieces ("Your", " order", " has"...). Text to
speech sounds wrong if it gets single words, and slow if it has to wait for the
whole reply. One sentence at a time is the best of both.

    splitter = SentenceSplitter()
    splitter.add("Your order shipped. It will")   -> ["Your order shipped."]
    splitter.add(" arrive today.")                -> []
    splitter.finish()                             -> "It will arrive today."
"""

import re


# A sentence ends at . ! ? or the Hindi full stop, followed by a space, or at a
# new line. The space matters: it keeps "872.64" in one piece. The optional
# quote or bracket covers endings such as: "delivered."
SENTENCE_END = re.compile(r"[.!?\u0964]+[\"'\u201d\u2019)]*(?=\s)|\n")

# A dot after these is not the end of a sentence: "Rs. 500", "Dr. Rao", "1. Mug"
NOT_AN_END = re.compile(
    r"(?:\b(?:rs|mr|mrs|ms|dr|no|st|vs|approx|e\.g|i\.e)|(?:^|\n)\s*\d+)\.$",
    re.IGNORECASE
)


class SentenceSplitter:

    def __init__(self):
        self.buffer = ""

    # Add the next piece of text. Returns the sentences that are now complete.
    def add(self, text: str) -> list[str]:

        self.buffer += text

        sentences = []
        start = 0

        for match in SENTENCE_END.finditer(self.buffer):

            candidate = self.buffer[start:match.end()]

            if NOT_AN_END.search(candidate):
                continue

            if candidate.strip():
                sentences.append(candidate.strip())

            start = match.end()

        # Keep the unfinished part for the next call
        self.buffer = self.buffer[start:]

        return sentences

    # The reply is over, so whatever is left is the last sentence
    def finish(self) -> str:

        rest = self.buffer.strip()
        self.buffer = ""

        return rest
