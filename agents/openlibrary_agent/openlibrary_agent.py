"""
Open Library Agent

Searches books from Open Library using the free API.
No authentication required.

Policy: Defined in policy.json
"""

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from typing import Dict, Any
import re
import asyncio
import httpx
from shared.afdo_base import aFDOBase
from shared.utils import keyword_query



_QUOTED = re.compile(r"[\"“‘']([^\"“”‘’']{2,}?)[\"”’']")
_AUTHOR_PATTERNS = [
    re.compile(r"\bbooks?\s+(?:written\s+)?by\s+([A-Z][\w.\-]*(?:\s+[A-Z][\w.\-]*)+)"),
    re.compile(r"\bhas\s+([A-Z][\w.\-]*(?:\s+[A-Z][\w.\-]*)+)\s+written\b"),
    re.compile(r"\bby\s+([A-Z][\w.\-]*(?:\s+[A-Z][\w.\-]*)+)"),
]


def _norm_title(text: str) -> str:
    """Lower-case, accents and punctuation removed, for comparing book titles."""
    import unicodedata
    text = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode()
    return " ".join(re.sub(r"[^a-z0-9 ]", " ", text.lower()).split())


def rank_books(books, title):
    """Exact title match first (with or without subtitle), then containment, then the
    most widely published work (Open Library's relevance order often puts single-edition
    reprints first)."""
    want = _norm_title(title)

    def key(b):
        have, main = _norm_title(b["title"]), _norm_title(b["title"].split(":")[0])
        return (want in (have, main), bool(want) and bool(have) and (want in have or have in want),
                b.get("edition_count") or 0)
    return sorted(books, key=key, reverse=True)


def parse_book_request(text: str):
    """Extract (title, author) from requests such as "Find the book 'X' by Y",
    "Find books by Y about Z" or "Which books has Y written?". Either may be None."""
    text = text or ""
    quoted = _QUOTED.search(text)
    title = quoted.group(1).strip() if quoted else None
    author = None
    for pattern in _AUTHOR_PATTERNS:
        m = pattern.search(text)
        if m:
            author = m.group(1).strip().rstrip(".,;:!?")
            break
    return title, author

class OpenLibraryAgent(aFDOBase):
    """
    Open Library Agent - Searches books and references.

    API: https://openlibrary.org/dev/docs/api/search
    No authentication required.

    Capabilities:
    - search_books: Search for books
    - get_book_info: Get detailed book information
    """

    def __init__(self):
        super().__init__(
            name="Open Library Agent",
            fdo_type="21.T11148/type-data-source-v1",
            operations=[
                "receive_query",
                "search_books",
                "get_book_info",
                "find_references"
            ],
            port=8012,
            cost=0.01,
            has_llm=False,
            specialization="books_references"
        )

        self.base_url = "https://openlibrary.org"
        self.logger.info(self.name, "📚 Open Library Agent initialized")

    def get_metadata_content(self) -> Dict[str, Any]:
        return {
            "description": "Searches books from Open Library",
            "version": "1.0.0",
            "agent_role": "data_source",
            "api_source": "Open Library API",
            "requires_auth": False
        }

    def get_self_description(self) -> Dict[str, Any]:
        """
        Return self-description with input schema.

        CRITICAL: Input schemas tell delegators HOW to prepare inputs!
        Following FAIR/FDO principles for machine-actionable metadata.
        """
        return {
            "agent_info": {
                "name": "Open Library Agent",
                "version": "1.0.0",
                "agent_type": "task",
                "description": "Searches the Open Library book catalogue: finds books by title, author or subject and returns titles, authors and publication years."
            },
            "capabilities": {
                "receive_query": {
                    "operation_type": "data_extraction",
                    "description": "Book catalogue search for a book or author, or books on a subject, from Open Library",
                    "input_schema": {
                        "type": "object",
                        "required": ["query"],
                        "properties": {"query": {"type": "string"}}
                    },
                    "output_schema": {
                        "type": "object",
                        "required": ["books", "count"],
                        "properties": {
                            "books": {"type": "array"},
                            "count": {"type": "integer"},
                            "query": {"type": "string"}
                        }
                    }
                },
                "search_books": {
                    "operation_type": "data_extraction",
                    "description": "Search for books",
                    "input_schema": {
                        "type": "object",
                        "required": ["query"],
                        "properties": {
                            "query": {
                                "type": "string",
                                "description": "Book title, author, or subject",

                                "format_requirements": {
                                    "rules": [
                                        "Extract book title, author name, or subject",
                                        "Remove conversational words (books about, find me)",
                                        "Preserve exact titles and author names",
                                        "For subjects, use broad categories"
                                    ],

                                    "transformation_examples": [
                                        {
                                            "user_query": "books about coffee",
                                            "correct_query": "coffee",
                                            "reasoning": "Remove 'books about', keep subject"
                                        },
                                        {
                                            "user_query": "1984 by George Orwell",
                                            "correct_query": "1984 Orwell",
                                            "reasoning": "Keep title and author, remove 'by'"
                                        },
                                        {
                                            "user_query": "find me books by Asimov",
                                            "correct_query": "Asimov",
                                            "reasoning": "Extract author name only"
                                        }
                                    ]
                                }
                            },
                            "limit": {
                                "type": "integer",
                                "default": 5,
                                "minimum": 1,
                                "maximum": 20
                            }
                        }
                    },
                    "output_schema": {
                        "type": "object",
                        "required": ["books", "count"],
                        "properties": {
                            "books": {"type": "array"},
                            "count": {"type": "integer"}
                        }
                    },
                    "side_effects": [],
                    "idempotent": True
                },
                "get_book_info": {
                    "operation_type": "data_extraction",
                    "input_schema": {
                        "type": "object",
                        "required": ["work_id"],
                        "properties": {
                            "work_id": {"type": "string"}
                        }
                    },
                    "output_schema": {
                        "type": "object",
                        "properties": {
                            "title": {"type": "string"},
                            "description": {"type": "string"},
                            "subjects": {"type": "array"}
                        }
                    },
                    "side_effects": [],
                    "idempotent": True
                }
            },
            "technical_spec": {
                "runtime": "Python 3.10",
                "dependencies": ["httpx==0.27.0"],
                "resource_requirements": {
                    "memory_mb": 128,
                    "cpu_cores": 0.25
                }
            },
            "agent_attributes": {
                "has_llm": False,
                "autonomy_level": "task",
                "decision_policy": "autonomous",
                "can_delegate": True
            }
        }

    async def handle_operation(
        self,
        operation: str,
        caller_pid: str,
        parameters: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Handle Open Library operations."""

        if operation == "receive_query":
            # Natural-language request -> keyword search
            query = parameters.get("query") or parameters.get("message")
            if not query:
                raise ValueError("Missing 'query' parameter")
            limit = parameters.get("limit", 5)
            title, author = parse_book_request(query)
            if title:
                # Field search (title/author) and general search together: Open Library often
                # stores "Title: Subtitle" as title + subtitle, which the field search misses,
                # while the general search can miss exact titles. Merge, then rank.
                fielded, general = await asyncio.gather(
                    self._search_books({"title": title, "author": author, "limit": limit, "match_title": title}),
                    self._search_books({"query": f"{title} {author or ''}".strip(), "limit": limit,
                                        "match_title": title}),
                    return_exceptions=True)
                merged, seen = [], set()
                for res in (fielded, general):
                    if isinstance(res, dict):
                        for b in res.get("books", []):
                            if b.get("work_id") not in seen:
                                seen.add(b.get("work_id"))
                                merged.append(b)
                if merged:
                    books = rank_books(merged, title)[:limit]
                    return {"books": books, "count": len(books), "query": f"{title} / {author or ''}".strip(" /"),
                            "source": "Open Library", "extracted_by": self.pid}
            if title or author:
                result = await self._search_books({"title": title, "author": author, "limit": limit,
                                                   "match_title": title})
                if result.get("count"):
                    return result
            return await self._search_books({"query": keyword_query(query), "limit": limit})

        if operation == "search_books" or operation == "find_references":
            return await self._search_books(parameters)

        elif operation == "get_book_info":
            return await self._get_book_info(parameters)

        else:
            raise ValueError(f"Unknown operation: {operation}")

    async def _search_books(self, parameters: Dict[str, Any]) -> Dict[str, Any]:
        """Search Open Library for books."""

        query = parameters.get("query")
        title, author = parameters.get("title"), parameters.get("author")
        limit = parameters.get("limit", 5)

        if not (query or title or author):
            raise ValueError("Missing 'query' parameter")

        match_title = parameters.get("match_title")
        url = f"{self.base_url}/search.json"
        # With a known title, fetch more candidates and re-rank them below
        params = {"limit": 20 if match_title else min(limit, 20)}
        if query:
            params["q"] = query
        if title:
            params["title"] = title
        if author:
            params["author"] = author
        query = query or " / ".join(x for x in (title, author) if x)

        self.logger.info(self.name, f"📚 Searching books for: {query}")

        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                response = await client.get(url, params=params)
                response.raise_for_status()
                data = response.json()

            books = []
            for doc in data.get("docs", []):
                full_title = doc.get("title", "")
                if doc.get("subtitle"):
                    full_title = f"{full_title}: {doc['subtitle']}"
                book = {
                    "title": full_title,
                    "edition_count": doc.get("edition_count", 0),
                    "authors": doc.get("author_name", []),
                    "first_publish_year": doc.get("first_publish_year"),
                    "isbn": doc.get("isbn", [None])[0] if doc.get("isbn") else None,
                    "subject": doc.get("subject", [])[:3],
                    "work_id": doc.get("key", "").replace("/works/", "")
                }
                books.append(book)

            if match_title:
                books = rank_books(books, match_title)[:min(limit, 20)]

            self.logger.info(self.name, f"✅ Found {len(books)} books")

            return {
                "books": books,
                "count": len(books),
                "query": query,
                "source": "Open Library",
                "extracted_by": self.pid
            }

        except Exception as e:
            self.logger.error(self.name, f"❌ Search failed: {e}")
            raise

    async def _get_book_info(self, parameters: Dict[str, Any]) -> Dict[str, Any]:
        """Get detailed book information."""

        work_id = parameters.get("work_id")
        if not work_id:
            raise ValueError("Missing 'work_id' parameter")

        url = f"{self.base_url}/works/{work_id}.json"

        self.logger.info(self.name, f"📚 Fetching book info: {work_id}")

        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                response = await client.get(url)
                response.raise_for_status()
                data = response.json()

            # Description can be string or dict
            description = data.get("description", "")
            if isinstance(description, dict):
                description = description.get("value", "")

            book = {
                "title": data.get("title", ""),
                "description": description,
                "subjects": data.get("subjects", [])[:5],
                "work_id": work_id,
                "source": "Open Library",
                "extracted_by": self.pid
            }

            self.logger.info(self.name, f"✅ Retrieved book info")

            return book

        except Exception as e:
            self.logger.error(self.name, f"❌ Failed to fetch book: {e}")
            raise


if __name__ == "__main__":
    agent = OpenLibraryAgent()
    agent.run()
