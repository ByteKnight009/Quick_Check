import argparse
import json
from typing import Any

import httpx


def _parse_mcp_payload(resp: httpx.Response) -> dict[str, Any]:
    ctype = (resp.headers.get("content-type") or "").lower()
    text = resp.text.strip()
    if "text/event-stream" in ctype or text.startswith(("event:", "data:")):
        messages: list[dict[str, Any]] = []
        for line in text.splitlines():
            if line.startswith("data:"):
                raw = line[5:].strip()
                if raw:
                    messages.append(json.loads(raw))
        if not messages:
            raise RuntimeError(f"Empty SSE response: {text[:300]}")
        return messages[-1]
    return resp.json()


def _extract_tool_json(rpc_response: dict[str, Any]) -> Any:
    if "error" in rpc_response:
        raise RuntimeError(f"MCP RPC error: {rpc_response['error']}")
    result = rpc_response.get("result", {})
    if "structuredContent" in result and result["structuredContent"] is not None:
        return result["structuredContent"]
    for block in result.get("content", []):
        if block.get("type") == "text" and block.get("text"):
            try:
                return json.loads(block["text"])
            except json.JSONDecodeError:
                return block["text"]
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="Live end-to-end test for QuickCheck MCP /mcp/ endpoint.")
    parser.add_argument("--url", default="http://127.0.0.1:8000/mcp/")
    args = parser.parse_args()

    headers: dict[str, str] = {
        "Accept": "application/json, text/event-stream",
        "Content-Type": "application/json",
    }

    with httpx.Client(timeout=45.0) as client:
        # 1. initialize
        r_init = client.post(
            args.url,
            headers=headers,
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-03-26",
                    "capabilities": {},
                    "clientInfo": {"name": "quickcheck-live-probe", "version": "0.1.0"},
                },
            },
        )
        r_init.raise_for_status()
        session_id = r_init.headers.get("mcp-session-id")
        if session_id:
            headers["mcp-session-id"] = session_id
        init_msg = _parse_mcp_payload(r_init)
        server_info = init_msg.get("result", {}).get("serverInfo", {})
        print(f"[1. initialize] OK | server={server_info} | session_id={session_id or 'stateless'}")

        # 2. notifications/initialized
        r_notif = client.post(
            args.url,
            headers=headers,
            json={"jsonrpc": "2.0", "method": "notifications/initialized"},
        )
        print(f"[2. initialized notification] HTTP {r_notif.status_code}")

        # 3. tools/list
        r_list = client.post(
            args.url,
            headers=headers,
            json={"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
        )
        r_list.raise_for_status()
        tools = _parse_mcp_payload(r_list).get("result", {}).get("tools", [])
        print(f"[3. tools/list] Found {len(tools)} tools:")
        for t in tools:
            print(f"    - {t['name']}: {t.get('description', '').splitlines()[0]}")

        # 4. Call list_supported_platforms
        r_plats = client.post(
            args.url,
            headers=headers,
            json={
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "list_supported_platforms", "arguments": {}},
            },
        )
        r_plats.raise_for_status()
        plats_data = _extract_tool_json(_parse_mcp_payload(r_plats))
        print(f"\n[4. list_supported_platforms] {json.dumps(plats_data)}")

        # 5. Call compare_prices (live)
        r_comp = client.post(
            args.url,
            headers=headers,
            json={
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {
                    "name": "compare_prices",
                    "arguments": {"query": "Amul milk", "limit_per_platform": 6},
                },
            },
        )
        r_comp.raise_for_status()
        comp_data = _extract_tool_json(_parse_mcp_payload(r_comp))
        print(
            f"\n[5. compare_prices('Amul milk')] total_listings={comp_data['total_listings']} "
            f"| groups={len(comp_data['groups'])} | latency={comp_data['total_latency_ms']}ms"
        )
        for g in comp_data["groups"][:3]:
            plats = sorted({i["platform"] for i in g["listings"]})
            print(
                f"    * {g['canonical_title']} | platforms={plats} | "
                f"best={g['best_platform']} @ Rs.{g['best_price']} ({g['best_unit_price']})"
            )

        # 6. Call get_cheapest_basket (live)
        r_basket = client.post(
            args.url,
            headers=headers,
            json={
                "jsonrpc": "2.0",
                "id": 5,
                "method": "tools/call",
                "params": {
                    "name": "get_cheapest_basket",
                    "arguments": {"items": ["Amul milk", "Maggi", "Coca Cola"]},
                },
            },
        )
        r_basket.raise_for_status()
        basket_data = _extract_tool_json(_parse_mcp_payload(r_basket))
        print(
            f"\n[6. get_cheapest_basket] items={basket_data['item_count']} | "
            f"split=Rs.{basket_data['split_order_total']} | "
            f"best_single={basket_data['best_single_platform']} (Rs.{basket_data['best_single_total']}) | "
            f"latency={basket_data['total_latency_ms']}ms"
        )


if __name__ == "__main__":
    main()