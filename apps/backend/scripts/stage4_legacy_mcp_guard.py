"""Apply a narrow fail-closed Shopee write guard to the two old EasyBoss MCPs.

Their documented live order actions were TikTok/Lazada-only. Preserve reads,
previews and all existing TikTok/Lazada behavior. Run against the exact deployed
source file, write a separate candidate, inspect diff and restart the old MCP.
Never use this as the primary Seller fence.
"""
import sys
from pathlib import Path
import ast


def patch(source):
    lines=source.splitlines(keepends=True)
    tree=ast.parse(source)
    insertions=[]
    for node in tree.body:
        if not isinstance(node,ast.FunctionDef) or node.name not in ("eb_terima_pesanan","eb_kirim_barang"):
            continue
        for sub in node.body:
            if isinstance(sub,ast.Assign) and any(isinstance(t,ast.Name) and t.id=="r" for t in sub.targets) and isinstance(sub.value,ast.Call) and isinstance(sub.value.func,ast.Name) and sub.value.func.id=="_post" and any(k.arg=="write" and isinstance(k.value,ast.Constant) and k.value.value is True for k in sub.value.keywords):
                insertions.append((sub.lineno-1,node.name))
    if len(insertions) not in (1,2) or "eb_terima_pesanan" not in {name for _,name in insertions}:
        raise ValueError("Unexpected legacy write contract")
    if "STAGE4_LEGACY_SHOPEE_WRITE_GUARD" in source:
        raise ValueError("Already patched")
    for line,name in reversed(insertions):
        lines[line:line]=[
            "    # STAGE4_LEGACY_SHOPEE_WRITE_GUARD: only explicitly supported platforms\n",
            "    if str((L[0].get('orderInfo') or {}).get('platform') or L[0].get('platform') or '').lower() not in ('tiktok','lazada'):\n",
            "        return _out({'error':'Gunakan pengunci sumber ERP/Seller untuk tindakan Shopee; tidak ada pengiriman.'})\n",
        ]
    result="".join(lines)
    ast.parse(result)
    return result


if __name__=="__main__":
    if len(sys.argv)!=3:
        raise SystemExit("usage: stage4_legacy_mcp_guard.py source.py candidate.py")
    source=Path(sys.argv[1]); target=Path(sys.argv[2])
    if source.resolve()==target.resolve():
        raise SystemExit("use a separate candidate")
    target.write_text(patch(source.read_text()))
