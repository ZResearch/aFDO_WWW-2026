"""
Print the delegation trace of a request.

Usage:
    python scripts/view_trace.py <trace_file.json>     # one trace file
    python scripts/view_trace.py --latest              # latest top-level (Chat UI) trace
    python scripts/view_trace.py --latest --events     # also print every policy/trace event

The delegation table lists every hop of the request, including the hops of
nested delegations: delegator -> delegee, operation, depth, duration, status.
"""

import argparse
import json
import sys
from pathlib import Path

TRACE_DIR = Path("/tmp/afdo_traces")


def format_hops(hops):
    """Return the delegation table as text lines."""
    hops = sorted(hops, key=lambda h: h.get("started_at") or 0)
    lines = [f"{'#':>2}  {'delegator -> delegee':<52} {'operation':<22} {'depth':>5} {'time':>9}  status"]
    lines.append("-" * len(lines[0]) + "-" * 10)
    for i, hop in enumerate(hops, 1):
        indent = "  " * max((hop.get("depth") or 1) - 1, 0)
        pair = f"{indent}{hop.get('from')} -> {hop.get('to')}"
        duration = f"{hop['duration_ms']} ms" if hop.get("duration_ms") is not None else ""
        status = hop.get("status", "?") + (" (failover)" if hop.get("failed_over") else "")
        lines.append(f"{i:>2}  {pair:<52.52} {str(hop.get('operation')):<22.22} {hop.get('depth', ''):>5} {duration:>9}  {status}"
                     + (f"  [{hop['model']}]" if hop.get("model") else ""))
        if hop.get("error") and hop.get("status") != "success":
            lines.append(f"{'':>4}  ! {hop['error'][:110]}")
    return lines


def view_trace(filepath: str, show_events: bool = False):
    with open(filepath) as f:
        trace = json.load(f)

    summary = trace["summary"]
    print("=" * 100)
    print(f"REQUEST {summary['request_id']}: {summary.get('user_query', 'N/A')}")
    print("=" * 100)
    print(f"Duration: {summary['total_duration_ms']} ms   Status: {summary['status']}")
    metrics = summary.get("delegation") or {}
    if metrics:
        print(f"Delegations: {metrics.get('delegations')}   Max depth: {metrics.get('max_depth')}   "
              f"Failovers: {metrics.get('failovers')}   Registry lookups: {metrics.get('registry_lookups')} "
              f"({metrics.get('registry_lookup_ms')} ms)")

    hops = trace.get("hops") or []
    print()
    if hops:
        print("\n".join(format_hops(hops)))
    else:
        print("(no delegations)")

    if show_events:
        print("\nEVENTS")
        for event in trace.get("events", []):
            line = f"[{event['step_number']}] {event['agent_name']} {event['action_type'].upper()} {event['operation']}"
            if event.get("policy_rule"):
                line += f"  rule={event['policy_rule']}"
            if event.get("delegated_to"):
                line += f"  -> {event['delegated_to']}"
            if event.get("duration_ms"):
                line += f"  {event['duration_ms']} ms"
            if event.get("error"):
                line += f"  ERROR: {event['error']}"
            print(line)


def latest_root_trace():
    """Latest trace that is not nested in another request (i.e. the Chat UI's)."""
    traces = sorted(TRACE_DIR.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    for path in traces:
        try:
            with open(path) as f:
                if not json.load(f)["summary"].get("parent_request_id"):
                    return path
        except (OSError, ValueError, KeyError):
            continue
    return traces[0] if traces else None


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("trace_file", nargs="?")
    parser.add_argument("--latest", action="store_true", help="show the latest top-level trace")
    parser.add_argument("--events", action="store_true", help="also print all trace events")
    args = parser.parse_args()

    if args.latest:
        path = latest_root_trace()
        if not path:
            print(f"No traces found in {TRACE_DIR}")
            sys.exit(1)
        view_trace(str(path), args.events)
    elif args.trace_file:
        view_trace(args.trace_file, args.events)
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
