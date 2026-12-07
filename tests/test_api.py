import os
import sys

# 确保项目根目录在模块搜索路径中
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from gold_api import (
    fetch_gold_price,
    fetch_sina_gds_au9999,
    fetch_eastmoney_au9999,
    fetch_sina_hf_xau,
    fetch_yahoo_gc,
    fetch_sina_au9999,
    fetch_goldprice_org,
)


def main():
    print("--- 测试各数据源 ---")

    for label, fn in [
        ("新浪 gds_AU9999(沪金99)", fetch_sina_gds_au9999),
        ("东方财富 AU9999", fetch_eastmoney_au9999),
        ("新浪 Au9999(旧)", fetch_sina_au9999),
        ("GoldPrice CNY", lambda: fetch_goldprice_org("CNY")),
        ("Yahoo GC=F", fetch_yahoo_gc),
        ("新浪 hf_XAU(伦敦金)", fetch_sina_hf_xau),
    ]:
        r = fn()
        if r:
            print(f"{label}: price={r.price} {r.unit}  err='{r.error}'  src={r.source}")
        else:
            print(f"{label}: None")

    print()
    for cur in ("CNY", "USD"):
        d = fetch_gold_price(cur)
        if d.error:
            print(f"最终结果 [{cur}] ERROR:", d.error)
        else:
            sign = "+" if d.change >= 0 else ""
            print(
                f"最终结果 [{cur}]: {d.price} {d.unit}  "
                f"涨跌:{sign}{d.change} ({sign}{d.change_pct}%)  "
                f"开:{d.open_price} 高:{d.high} 低:{d.low}  来源:{d.source}"
            )


if __name__ == "__main__":
    main()
