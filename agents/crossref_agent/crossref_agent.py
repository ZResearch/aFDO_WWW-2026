"""
Crossref Agent - looks up DOIs and bibliographic records in Crossref.

Not started by start_system.sh: it is the agent that demo visitors register
*live* to see an unknown peer being discovered at run time:

    python agents/crossref_agent/crossref_agent.py

Within a few seconds it is in the registry, and a query such as
"Find the DOI of the paper 'Semantic Matching of Web Services Capabilities'" is routed to it.
"""

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from typing import Any, Dict

import httpx

from shared.afdo_base import aFDOBase
from shared.utils import keyword_query


class CrossrefAgent(aFDOBase):
    """Bibliographic lookup in the public Crossref REST API."""

    API = "https://api.crossref.org/works"

    def __init__(self):
        super().__init__(
            name="Crossref Agent",
            fdo_type="21.T11148/type-data-source-v1",
            operations=["receive_query", "find_doi"],
            port=8015,
            cost=0.01,
            has_llm=False,
            specialization="bibliographic_metadata"
        )

    def get_metadata_content(self) -> Dict[str, Any]:
        return {
            "description": "Looks up DOIs and bibliographic metadata of scholarly works in Crossref",
            "version": "1.0.0",
            "data_source": "Crossref REST API (public, no authentication)"
        }

    def get_self_description(self) -> Dict[str, Any]:
        works_output = {
            "type": "object",
            "required": ["works", "count"],
            "properties": {"works": {"type": "array"}, "count": {"type": "integer"}, "query": {"type": "string"}}
        }
        query_input = {"type": "object", "required": ["query"], "properties": {"query": {"type": "string"}}}
        return {
            "agent_info": {
                "name": "Crossref Agent",
                "version": "1.0.0",
                "agent_type": "task",
                "description": "Finds the DOI, authors, venue and year of scholarly articles and papers in the Crossref registry of publications"
            },
            "capabilities": {
                "receive_query": {
                    "operation_type": "data_extraction",
                    "description": "Find the DOI and bibliographic record of a scholarly article or paper given its title",
                    "input_schema": query_input,
                    "output_schema": works_output
                },
                "find_doi": {
                    "operation_type": "data_extraction",
                    "description": "Look up the DOI (digital object identifier) of a publication by title",
                    "input_schema": query_input,
                    "output_schema": works_output
                }
            },
            "technical_spec": {"runtime": "Python 3.10", "dependencies": ["httpx==0.25.0"]},
            "agent_attributes": {"has_llm": False, "autonomy_level": "task",
                                 "decision_policy": "hardcoded", "can_delegate": False}
        }

    async def handle_operation(self, operation: str, caller_pid: str, parameters: Dict[str, Any]) -> Dict[str, Any]:
        if operation not in ("receive_query", "find_doi"):
            raise ValueError(f"Unknown operation: {operation}")
        query = parameters.get("query") or parameters.get("message")
        if not query:
            raise ValueError("Missing 'query' parameter")
        query = keyword_query(query)
        for prefix in ("the doi of ", "doi of ", "doi for "):
            if query.lower().startswith(prefix):
                query = query[len(prefix):]
        query = query.strip("\"'“” ")

        async with httpx.AsyncClient(timeout=15.0, headers={"User-Agent": "aFDO-demo/1.0"}) as client:
            response = await client.get(self.API, params={"query.bibliographic": query, "rows": 5})
            response.raise_for_status()
            items = response.json().get("message", {}).get("items", [])

        works = []
        for item in items:
            authors = [" ".join(filter(None, [a.get("given"), a.get("family")])) for a in item.get("author", [])[:5]]
            year = ((item.get("issued") or {}).get("date-parts") or [[None]])[0][0]
            works.append({
                "title": (item.get("title") or [""])[0],
                "doi": item.get("DOI"),
                "url": f"https://doi.org/{item.get('DOI')}" if item.get("DOI") else None,
                "authors": authors,
                "venue": (item.get("container-title") or [""])[0],
                "year": year,
            })
        return {"works": works, "count": len(works), "query": query, "source": "Crossref"}


if __name__ == "__main__":
    CrossrefAgent().run()
