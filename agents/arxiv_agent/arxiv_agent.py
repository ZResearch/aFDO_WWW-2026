"""
ArXiv Agent

Searches scientific papers from ArXiv using the free API.
No authentication required.

Policy: Defined in policy.json
"""

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from typing import Dict, Any, Optional
import asyncio
import time
import httpx
import xml.etree.ElementTree as ET
from shared.afdo_base import aFDOBase
from shared.utils import keyword_query, research_topic, arxiv_search_query  # noqa: F401


class ArxivAgent(aFDOBase):
    """
    ArXiv Agent - Searches scientific papers.

    API: http://export.arxiv.org/api/query
    No authentication required.

    Capabilities:
    - search_papers: Search for research papers
    - get_paper_abstract: Get specific paper by ID
    """

    def __init__(self):
        super().__init__(
            name="ArXiv Agent",
            fdo_type="21.T11148/type-data-source-v1",
            operations=[
                "receive_query",  # Universal cascading entry point
                "search_papers",
                "get_paper_abstract",
                "find_research"
            ],
            port=8011,
            cost=0.02,
            has_llm=False,
            specialization="scientific_research"
        )

        self.base_url = "https://export.arxiv.org/api/query"
        self.logger.info(self.name, "📄 ArXiv Agent initialized")

    def get_metadata_content(self) -> Dict[str, Any]:
        return {
            "description": "Searches the arXiv preprint repository and returns a list of recent research papers on a topic, with titles, authors, abstracts and links.",
            "version": "1.0.0",
            "agent_role": "data_source",
            "api_source": "ArXiv API",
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
                "name": "ArXiv Agent",
                "version": "1.0.0",
                "agent_type": "task",
                "description": "Searches the arXiv preprint repository and returns a list of recent research papers on a topic, with titles, authors, abstracts and links."
            },
            "capabilities": {
                "search_papers": {
                    "operation_type": "data_extraction",
                    "description": "Search for scientific papers on ArXiv",
                    "input_schema": {
                        "type": "object",
                        "required": ["query"],
                        "properties": {
                            "query": {
                                "type": "string",
                                "description": "Research keywords for ArXiv search",

                                "format_requirements": {
                                    "rules": [
                                        "Extract research keywords and technical terms",
                                        "Remove conversational phrases (recent, papers about, studies on)",
                                        "Use standard academic terminology",
                                        "Keep field-specific terms intact",
                                        "Combine related terms appropriately"
                                    ],

                                    "transformation_examples": [
                                        {
                                            "user_query": "recent advances in quantum computing",
                                            "correct_query": "quantum computing",
                                            "reasoning": "Remove 'recent advances', keep technical term"
                                        },
                                        {
                                            "user_query": "papers about neural networks",
                                            "correct_query": "neural networks",
                                            "reasoning": "Remove 'papers about', keep research term"
                                        },
                                        {
                                            "user_query": "machine learning research",
                                            "correct_query": "machine learning",
                                            "reasoning": "Remove generic 'research', keep technical term"
                                        }
                                    ]
                                }
                            },
                            "max_results": {
                                "type": "integer",
                                "default": 5,
                                "minimum": 1,
                                "maximum": 20
                            },
                            "related_to_title": {
                                "type": "boolean",
                                "default": False,
                                "description": "Treat the query as a paper title and return papers related to "
                                               "that paper (same arXiv category, overlapping title keywords), "
                                               "excluding the paper itself"
                            }
                        }
                    },
                    "output_schema": {
                        "type": "object",
                        "required": ["papers", "count"],
                        "properties": {
                            "papers": {"type": "array"},
                            "count": {"type": "integer"},
                            "query": {"type": "string"}
                        }
                    },
                    "side_effects": [],
                    "idempotent": True
                },
                "get_paper_abstract": {
                    "operation_type": "data_extraction",
                    "input_schema": {
                        "type": "object",
                        "required": ["arxiv_id"],
                        "properties": {
                            "arxiv_id": {"type": "string"}
                        }
                    },
                    "output_schema": {
                        "type": "object",
                        "properties": {
                            "title": {"type": "string"},
                            "abstract": {"type": "string"},
                            "authors": {"type": "array"}
                        }
                    },
                    "side_effects": [],
                    "idempotent": True
                },
                "receive_query": {
                    "operation_type": "query_processing",
                    "description": "List of recent research papers on a topic from arXiv",
                    "input_schema": {
                        "type": "object",
                        "required": ["query"],
                        "properties": {
                            "query": {
                                "type": "string",
                                "description": "Raw user query about research papers (no transformation needed)"
                            }
                        }
                    },
                    "output_schema": {
                        "type": "object",
                        "properties": {
                            "papers": {"type": "array"},
                            "answer": {"type": "string"},
                            "source": {"type": "string"},
                            "cascade_path": {"type": "string"}
                        }
                    },
                    "side_effects": ["may_delegate_to_llm"],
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
        """Handle ArXiv operations."""

        if operation == "receive_query":
            return await self._receive_query(parameters)

        elif operation == "search_papers" or operation == "find_research":
            return await self._search_papers(parameters)

        elif operation == "get_paper_abstract":
            return await self._get_paper_abstract(parameters)

        else:
            raise ValueError(f"Unknown operation: {operation}")

    async def _receive_query(self, parameters: Dict[str, Any]) -> Dict[str, Any]:
        """
        Universal entry point - receives raw user query.

        This is the cascading delegation pattern:
        1. Receive query
        2. Do what I can (search papers)
        3. Decide if I need help (synthesis/analysis)
        4. Delegate if needed
        5. Return complete answer
        """
        query = parameters.get("query") or parameters.get("message")

        if not query:
            raise ValueError("Missing 'query' or 'message' parameter")

        self.logger.info(self.name, f"📨 Received query: {query}")

        # Step 1: Search for papers (my core capability), with conversational words removed
        search_result = await self._search_papers({"query": research_topic(query), "max_results": 5})
        papers = search_result.get("papers", [])

        self.logger.info(self.name, f"   Found {len(papers)} papers")

        # Step 2: Check if user needs synthesis/analysis
        # Keywords that indicate need for deeper analysis
        needs_synthesis = any(keyword in query.lower() for keyword in [
            "breakthrough", "compare", "analyze", "summarize",
            "explain", "what are", "how do", "synthesize"
        ])

        if needs_synthesis and papers:
            self.logger.info(self.name, f"   🔄 Query needs synthesis - delegating to an LLM service")

            # Step 3: delegate the synthesis to an LLM service found in the registry
            try:
                candidates = await self.discover_by_operation_query(
                    query="Generate text with a large language model: answer a question, explain or synthesise information",
                    top_k=5
                )
                papers_text = "\n\n".join(
                    f"Paper {i+1}: {p['title']}\nAuthors: {', '.join(p['authors'][:5])}\nAbstract: {p['abstract'][:500]}"
                    for i, p in enumerate(papers[:3])
                )
                prompt = (f"Using only the papers below, answer: {query}\n\n{papers_text}\n\n"
                          f"Cite papers by their title.")

                def build_call(candidate):
                    if not self._candidate_offers(candidate, "generate_text"):
                        return None, None
                    return "generate_text", {"prompt": prompt, "max_tokens": 400}

                llm_result = await self._delegate_with_failover(candidates, build_call, query=query)
                llm_data = llm_result.get('data', llm_result) if isinstance(llm_result, dict) else {}
                return {
                    "answer": llm_data.get("text", ""),
                    "papers": papers,
                    "count": len(papers),
                    "query": query,
                    "source": "ArXiv + LLM synthesis"
                }
            except Exception as e:
                self.logger.warning(self.name, f"   ⚠️ Synthesis delegation failed: {e}, returning raw papers")

        # Step 4: Return papers directly if no synthesis needed
        return {
            "papers": papers,
            "count": len(papers),
            "query": query,
            "source": "ArXiv",
            "extracted_by": self.pid
        }

    # arXiv API terms of use: no more than one request every three seconds
    _ARXIV_MIN_INTERVAL = 3.1
    _arxiv_lock: Optional[asyncio.Lock] = None
    _arxiv_last_request = 0.0

    async def _polite_get(self, params: Dict[str, Any], attempts: int = 3) -> str:
        """GET the arXiv API, rate-limited, retrying on 429/503 and timeouts."""
        cls = type(self)
        if cls._arxiv_lock is None:
            cls._arxiv_lock = asyncio.Lock()
        last_error: Optional[Exception] = None
        for attempt in range(attempts):
            async with cls._arxiv_lock:
                wait = cls._arxiv_last_request + cls._ARXIV_MIN_INTERVAL - time.monotonic()
                if wait > 0:
                    await asyncio.sleep(wait)
                try:
                    async with httpx.AsyncClient(timeout=30.0) as client:
                        response = await client.get(self.base_url, params=params)
                except httpx.TimeoutException as e:
                    last_error = e
                    response = None
                finally:
                    cls._arxiv_last_request = time.monotonic()
            if response is not None:
                if response.status_code not in (429, 500, 502, 503, 504):
                    response.raise_for_status()
                    return response.text
                last_error = httpx.HTTPStatusError(
                    f"arXiv API returned {response.status_code}", request=response.request, response=response)
                retry_after = response.headers.get("Retry-After", "")
                delay = float(retry_after) if retry_after.isdigit() else 5.0 * (attempt + 1)
            else:
                delay = 5.0 * (attempt + 1)
            if attempt + 1 < attempts:
                self.logger.warning(self.name, f"   arXiv API busy ({last_error}); retrying in {delay:.0f}s")
                await asyncio.sleep(min(delay, 20.0))
        raise last_error or RuntimeError("arXiv API request failed")

    async def _related_papers(self, title: str, max_results: int) -> Dict[str, Any]:
        """Papers related to the paper with the given title: find the paper itself
        (all title keywords required), then search its primary arXiv category for
        any of the title keywords (subtitle first), excluding the paper."""
        import re
        ns = {'atom': 'http://www.w3.org/2005/Atom', 'arxiv': 'http://arxiv.org/schemas/atom'}
        norm = lambda t: " ".join(re.sub(r"[^a-z0-9 ]", " ", (t or "").lower()).split())
        category = None
        own = await self._polite_get({"search_query": arxiv_search_query(title), "start": 0, "max_results": 1})
        entry = ET.fromstring(own).find('atom:entry', ns)
        if entry is not None:
            cat = entry.find('arxiv:primary_category', ns)
            category = cat.get('term') if cat is not None else None
        head, _, tail = title.partition(":")
        words = arxiv_search_query(f"{tail} {head}" if tail else title, require_all=True)
        words = [w.split(":", 1)[1] for w in words.split(" AND ")] if " AND " in words else [words.split(":", 1)[1]]
        keywords = " OR ".join(f"all:{w}" for w in words[:6])
        search_query = f"cat:{category} AND ({keywords})" if category else f"({keywords})"
        self.logger.info(self.name, f"📄 Related papers for '{title[:60]}': {search_query}")
        result = await self._search_papers({"query": "_raw_", "_raw_query": search_query,
                                            "max_results": max_results + 1})
        papers = [p for p in result["papers"] if norm(p["title"]) != norm(title)][:max_results]
        return {"papers": papers, "count": len(papers), "query": title, "category": category,
                "source": "ArXiv", "extracted_by": self.pid}

    async def _search_papers(self, parameters: Dict[str, Any]) -> Dict[str, Any]:
        """Search ArXiv for papers."""

        # Accept both 'query' and 'topic' for backward compatibility
        query = parameters.get("query") or parameters.get("topic")
        max_results = parameters.get("max_results", 5)

        if not query:
            raise ValueError("Missing 'query' or 'topic' parameter")

        if parameters.get("related_to_title"):
            return await self._related_papers(query, max_results)

        self.logger.info(self.name, f"📄 Searching ArXiv for: {query} (max {max_results})")

        try:
            ns = {'atom': 'http://www.w3.org/2005/Atom'}
            # All keywords required first; if that finds nothing, the broader any-field search
            raw_query = parameters.get("_raw_query")
            for require_all in ((None,) if raw_query else (True, False)):
                params = {
                    "search_query": raw_query or arxiv_search_query(query, require_all=require_all),
                    "start": 0,
                    "max_results": min(max_results, 20)
                }
                xml_data = await self._polite_get(params)
                root = ET.fromstring(xml_data)
                if root.findall('atom:entry', ns):
                    break

            papers = []
            for entry in root.findall('atom:entry', ns):
                title_elem = entry.find('atom:title', ns)
                summary_elem = entry.find('atom:summary', ns)
                published_elem = entry.find('atom:published', ns)
                id_elem = entry.find('atom:id', ns)

                paper = {
                    "title": title_elem.text.strip() if title_elem is not None else "",
                    "authors": [
                        author.find('atom:name', ns).text
                        for author in entry.findall('atom:author', ns)
                    ],
                    "abstract": summary_elem.text.strip() if summary_elem is not None else "",
                    "published": published_elem.text if published_elem is not None else "",
                    "arxiv_id": id_elem.text.split('/abs/')[-1] if id_elem is not None else "",
                    "url": id_elem.text if id_elem is not None else ""
                }
                papers.append(paper)

            self.logger.info(self.name, f"✅ Found {len(papers)} papers")

            return {
                "papers": papers,
                "count": len(papers),
                "query": query,
                "source": "ArXiv",
                "extracted_by": self.pid
            }

        except Exception as e:
            self.logger.error(self.name, f"❌ Search failed: {e}")
            raise

    async def _get_paper_abstract(self, parameters: Dict[str, Any]) -> Dict[str, Any]:
        """Get specific paper by ArXiv ID."""

        arxiv_id = parameters.get("arxiv_id")
        if not arxiv_id:
            raise ValueError("Missing 'arxiv_id' parameter")

        params = {"id_list": arxiv_id}

        self.logger.info(self.name, f"📄 Fetching paper: {arxiv_id}")

        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                response = await client.get(self.base_url, params=params)
                response.raise_for_status()
                xml_data = response.text

            root = ET.fromstring(xml_data)
            ns = {'atom': 'http://www.w3.org/2005/Atom'}

            entry = root.find('atom:entry', ns)
            if entry is None:
                raise ValueError(f"Paper not found: {arxiv_id}")

            title_elem = entry.find('atom:title', ns)
            summary_elem = entry.find('atom:summary', ns)
            published_elem = entry.find('atom:published', ns)

            paper = {
                "title": title_elem.text.strip() if title_elem is not None else "",
                "abstract": summary_elem.text.strip() if summary_elem is not None else "",
                "authors": [
                    author.find('atom:name', ns).text
                    for author in entry.findall('atom:author', ns)
                ],
                "published": published_elem.text if published_elem is not None else "",
                "arxiv_id": arxiv_id,
                "url": entry.find('atom:id', ns).text,
                "source": "ArXiv",
                "extracted_by": self.pid
            }

            self.logger.info(self.name, f"✅ Retrieved paper")

            return paper

        except Exception as e:
            self.logger.error(self.name, f"❌ Failed to fetch paper: {e}")
            raise


if __name__ == "__main__":
    agent = ArxivAgent()
    agent.run()
