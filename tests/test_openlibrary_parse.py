"""Request parsing of the Open Library agent (structured title/author search)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from agents.openlibrary_agent.openlibrary_agent import parse_book_request


def test_title_and_author():
    assert parse_book_request("Find the book 'Weaving the Web' by Tim Berners-Lee.") == ("Weaving the Web", "Tim Berners-Lee")


def test_author_only():
    assert parse_book_request("Which books has Tim Berners-Lee written?") == (None, "Tim Berners-Lee")
    assert parse_book_request("Find books by Michael Wooldridge about multi-agent systems.") == (None, "Michael Wooldridge")


def test_quoted_title_only():
    assert parse_book_request("Who wrote 'Artificial Intelligence: A Modern Approach'?") == ("Artificial Intelligence: A Modern Approach", None)


def test_plain_request_falls_back():
    assert parse_book_request("Find the book Thinking, Fast and Slow") == (None, None)
