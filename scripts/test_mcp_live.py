"""End-to-end Streamable HTTP MCP verification for QuickCheck."""

from __future__ import annotations

import argparse
import json
import sys
import time
from typing import Any

import httpx

DEFAULT_URL = "http://127.0.0.1:8000/mcp/"


class McpHttpClient:
    def __init__(self, url: str, timeout: float = 120.0) -> None:
        self.url = url
        self.session_id: str | None = None
        self._req_id = 0
        self._client = httpx.Client(timeout=timeout, follow_redirects=True)

    def close(self) -> None:
        self._client.close()

    def _headers(self) -> dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        if self.session_id:
            headers["mcp-session-id"] = self.session_id
        return headers

    @staticmethod
    def _parse_body(resp: httpx.Response) -> dict[str, Any]:
        ctype = resp.headers.get("content-type", "").lower()
        if "text/event-stream" in ctype:
            last_obj: dict[str, Any] | None = None
            for line in resp.text.splitlines():
                if line.startswith("data:"):
                    raw = line[5:].strip()
                    if not raw:
                        continue
                    try:
                        parsed = json.loads(raw)
                        if isinstance(parsed, dict):
                            last_obj = parsed
                    except json.JSONDecodeError:
                        continue
            if last_obj is None:
                raise RuntimeError(f"Empty/unparseable SSE response: {resp.text[:300]}")
            return last_obj
        return resp.json()

    def rpc(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        self._req_id += 1
        payload: dict[str, Any] = {
            "jsonrpc": "2.0",
            "id": self._req_id,
            "method": method,
        }
        if params is not None:
            payload["params"] = params

        resp = self._client.post(self.url, headers=self._headers(), json=payload)
        resp.raise_for_status()
        sid = resp.headers.get("mcp-session-id")
        if sid:
            self.session_id = sid
        data = self._parse_body(resp)
        if "error" in data:
            raise RuntimeError(f"MCP RPC error on {method}: {data['error']}")
        return data

    def notify(self, method: str) -> None:
        payload = {"jsonrpc": "2.0", "method": method}
        resp = self._client.post(self.url, headers=self._headers(), json=payload)
        resp.raise_for_status()

    def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
        data = self.rpc(
            "tools/call",
            {"name": name, "arguments": arguments or {}},
        )
        result = data.get("result", {})
        if result.get("isError"):
            raise RuntimeError(f"Tool {name} returned error: {result}")
        structured = result.get("structuredContent")
        if isinstance(structured, dict):
            return structured
        for block in result.get("content", []):
            if isinstance(block, dict) and block.get("type") == "text":
                return json.loads(block["text"])
        raise RuntimeError(f"Unexpected tools/call payload for {name}: {result}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify QuickCheck MCP server over Streamable HTTP")
    parser.add_argument("--url", default=DEFAULT_URL, help="MCP endpoint URL")
    parser.add_argument("--query", default="kurkure", help="Product search query")
    parser.add_argument("--lat", type=float, default=12.9716)
    parser.add_argument("--lon", type=float, default=77.5946)
    parser.add_argument("--pincode", default="560001")
    args = parser.parse_args()

    client = McpHttpClient(args.url)
    try:
        t0 = time.perf_counter()
        init = client.rpc(
            "initialize",
            {
                "protocolVersion": "2025-03-26",
                "capabilities": {},
                "clientInfo": {"name": "quickcheck-mcp-verifier", "version": "1.0.0"},
            },
        )
        client.notify("notifications/initialized")
        server_info = init.get("result", {}).get("serverInfo", {})
        print(
            f"[OK] Handshake ({(time.perf_counter() - t0) * 1000:.0f}ms) -> "
            f"{server_info.get('name', 'QuickCheck')} | session={client.session_id}"
        )

        tools_resp = client.rpc("tools/list")
        tool_names = sorted(t["name"] for t in tools_resp.get("result", {}).get("tools", []))
        expected = {"list_supported_platforms", "compare_prices", "get_cheapest_basket"}
        missing = expected - set(tool_names)
        if missing:
            raise RuntimeError(f"Missing expected MCP tools: {sorted(missing)}")
        print(f"[OK] Tools registered: {tool_names}")

        plats = client.call_tool("list_supported_platforms")
        print(
            f"[OK] Platforms: {plats.get('enabled_platforms') or plats.get('platforms')} | "
            f"mode={plats.get('adapter_mode')} | cache={plats.get('cache_backend')}"
        )

        t1 = time.perf_counter()
        cmp_data = client.call_tool(
            "compare_prices",
            {
                "query": args.query,
                "lat": args.lat,
                "lon": args.lon,
                "pincode": args.pincode,
            },
        )
        statuses = cmp_data.get("platform_statuses", [])
        groups = cmp_data.get("groups", [])
        print(
            f"\n[OK] compare_prices('{args.query}') in {(time.perf_counter() - t1):.2f}s -> "
            f"{cmp_data.get('total_listings', 0)} listings, {len(groups)} groups"
        )
        for st in statuses:
            print(
                f"     - {st['platform']:9s}: ok={st['ok']} items={len(st.get('items', [])):2d} "
                f"latency={st.get('latency_ms', 0)}ms cached={st.get('cached')} err={st.get('error')}"
            )

        t2 = time.perf_counter()
        basket = client.call_tool(
            "get_cheapest_basket",
            {
                "items": ["Amul milk", "Maggi", "Tata salt", args.query],
                "mode": "unit",
                "include_fees": True,
                "free_delivery_platforms": ["zepto"],
                "lat": args.lat,
                "lon": args.lon,
                "pincode": args.pincode,
            },
        )
        assert basket.get("include_fees") is True
        assert "split_order_grand_total" in basket
        assert "recommended_strategy" in basket
        print(
            f"\n[OK] get_cheapest_basket (fees=True, pass=['zepto']) in {(time.perf_counter() - t2):.2f}s"
        )
        print(f"     - Recommended : {basket.get('recommended_strategy')}")
        print(
            f"     - Best Single : {basket.get('best_single_platform')} -> "
            f"Items Rs.{basket.get('best_single_total')} | "
            f"Grand Rs.{basket.get('best_single_grand_total')}"
        )
        print(
            f"     - Split Order : Items Rs.{basket.get('split_order_total')} + "
            f"Fees Rs.{basket.get('split_order_fees')} = "
            f"Grand Rs.{basket.get('split_order_grand_total')} "
            f"(net savings Rs.{basket.get('net_split_savings')})"
        )
        print("\nALL MCP CHECKS PASSED.")
        return 0
    finally:
        client.close()


if __name__ == "__main__":
    sys.exit(main())