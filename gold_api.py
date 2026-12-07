"""
ITGeeker Gold Widget - 黄金价格数据获取模块
数据源（按优先级）:
  CNY（沪金99）:
    1. 新浪财经 gds_AU9999（上海黄金交易所 Au99.99 / 沪金99 实时行情）
    2. 东方财富 push2 JSONP（secid=118.AU9999，上海黄金交易所 Au9999）
    3. 新浪财经 Au9999（兼容保留）
    4. GoldPrice.org JSON（人民币/克）
    5. Yahoo Finance GC=F（美元/盎司）→ 汇率转换
  USD:
    1. Yahoo Finance GC=F（美元/盎司）
    2. 新浪财经 hf_XAU（伦敦金现货 XAU/USD）
    3. GoldPrice.org JSON（美元/盎司）
开发者: 技术奇客ITGeeker.net
版本: v1.4.0.0
"""

import requests
import json
import re
import time
from datetime import datetime
from typing import Optional


# ---------------------------------------------------------------------------
# 数据结构
# ---------------------------------------------------------------------------
class GoldPriceData:
    """黄金价格数据容器"""

    def __init__(self):
        self.price: float = 0.0
        self.open_price: float = 0.0
        self.change: float = 0.0
        self.change_pct: float = 0.0
        self.high: float = 0.0
        self.low: float = 0.0
        self.prev_close: float = 0.0
        self.currency: str = "CNY"
        self.unit: str = "元/克"
        self.timestamp: datetime = datetime.now()
        self.source: str = ""
        self.error: str = ""

    @property
    def is_up(self) -> bool:
        return self.change >= 0


# ---------------------------------------------------------------------------
# 通用请求辅助
# ---------------------------------------------------------------------------
_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
}


def _get(url: str, timeout=10, extra_headers: dict = None, encoding=None) -> Optional[requests.Response]:
    h = dict(_HEADERS)
    if extra_headers:
        h.update(extra_headers)
    try:
        resp = requests.get(url, headers=h, timeout=timeout)
        if encoding:
            resp.encoding = encoding
        return resp
    except Exception:
        return None


# ---------------------------------------------------------------------------
# 数据源 1：新浪财经黄金行情（gds_AU9999 沪金99 / hf_XAU 伦敦金等）
# ---------------------------------------------------------------------------
_SINA_LINE_RE = re.compile(r'var\s+hq_str_([a-zA-Z0-9_]+)="([^"]*)";')


def _safe_float(value: str, default: float = 0.0) -> float:
    try:
        return float(value) if value and value.strip() else default
    except (TypeError, ValueError):
        return default


def parse_sina_quote(
    response_text: str,
    code: str,
    currency: str,
    unit: str,
    source: str,
) -> Optional[GoldPriceData]:
    """
    解析新浪财经 gds_* / hf_* 行情响应（参考 Android 端 GoldApiService 实现）。
    逗号分隔字段索引:
      [0]=当前价  [4]=最高价  [5]=最低价  [6]=更新时间
      [7]=昨收价  [8]=今开价  [12]=更新日期 [13]=品种名称
    """
    for line in response_text.splitlines():
        m = _SINA_LINE_RE.search(line.strip())
        if not m or m.group(1) != code:
            continue
        data_str = m.group(2).strip()
        if not data_str:
            continue

        tokens = data_str.split(",")
        if len(tokens) < 9:
            continue

        current_price = _safe_float(tokens[0])
        high_price = _safe_float(tokens[4])
        low_price = _safe_float(tokens[5])
        prev_close = _safe_float(tokens[7])
        open_price = _safe_float(tokens[8])

        actual_price = (
            current_price
            if current_price > 0.0
            else (prev_close if prev_close > 0.0 else open_price)
        )
        if actual_price <= 0.0:
            return None

        change = actual_price - prev_close if prev_close > 0.0 else 0.0
        change_pct = (change / prev_close) * 100.0 if prev_close > 0.0 else 0.0
        precision = 3 if currency == "CNY" else 2

        d = GoldPriceData()
        d.currency = currency
        d.unit = unit
        d.price = round(actual_price, precision)
        d.prev_close = round(prev_close, precision)
        d.open_price = round(open_price, precision)
        d.high = round(high_price, precision)
        d.low = round(low_price, precision)
        d.change = round(change, 3)
        d.change_pct = round(change_pct, 3)
        d.timestamp = datetime.now()
        d.source = source
        return d

    return None


def fetch_sina_quote(
    code: str,
    currency: str,
    unit: str,
    source: str,
    timeout: int = 8,
) -> Optional[GoldPriceData]:
    """通过新浪财经接口拉取指定品种代码的实时行情。"""
    resp = _get(
        f"https://hq.sinajs.cn/list={code}",
        timeout=timeout,
        extra_headers={"Referer": "https://finance.sina.com.cn"},
        encoding="gb18030",
    )
    if not resp or resp.status_code != 200:
        return None
    return parse_sina_quote(resp.text, code, currency, unit, source)


def fetch_sina_gds_au9999(timeout: int = 8) -> Optional[GoldPriceData]:
    """新浪财经沪金99（上海黄金交易所 Au99.99，代码 gds_AU9999，元/克）。"""
    return fetch_sina_quote(
        code="gds_AU9999",
        currency="CNY",
        unit="元/克",
        source="新浪财经(沪金99)",
        timeout=timeout,
    )


def fetch_sina_hf_xau(timeout: int = 8) -> Optional[GoldPriceData]:
    """新浪财经伦敦金现货（XAU/USD，代码 hf_XAU，美元/盎司）。"""
    return fetch_sina_quote(
        code="hf_XAU",
        currency="USD",
        unit="$/oz",
        source="新浪财经(伦敦金)",
        timeout=timeout,
    )


# ---------------------------------------------------------------------------
# 数据源 2：东方财富 push2 JSONP（secid=118.AU9999，上海黄金交易所 Au9999）
# ---------------------------------------------------------------------------
# 多个 ut 候选，模拟不同浏览器指纹（push2 风控时轮换）
_EASTMONEY_UT_CANDIDATES = [
    "fa5fd054e8e60d3c5f10c1e7c7c1e7c7",
    "bd1d9dd1ddcddd89c8b9949a33c0e21a",
    "b288da1e9e85e1e1e85e1e1e85e1e1e1",
]

# push2 主域被风控时备用的镜像
_EASTMONEY_HOSTS = [
    "https://push2.eastmoney.com",
    "https://82.push2.eastmoney.com",
    "https://83.push2.eastmoney.com",
    "https://84.push2.eastmoney.com",
]


def _try_eastmoney_once(host: str, ut: str, fields: str, timeout: int) -> Optional[dict]:
    """尝试一次 push2 调用，返回解析后的 data 字典或 None。"""
    ts = int(time.time() * 1000)
    cb = f"jQuery1124{ts % 100000000}_{ts}"
    url = (
        f"{host}/api/qt/stock/get"
        f"?secid=118.AU9999"
        f"&fields={fields}"
        f"&invt=2&fltt=2"
        f"&cb={cb}"
        f"&_={ts}"
        f"&ut={ut}"
    )
    try:
        resp = requests.get(
            url,
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/124.0.0.0 Safari/537.36"
                ),
                "Referer": "https://quote.eastmoney.com/globalfuture/AU9999.html",
                "Accept": "*/*",
                "Accept-Language": "zh-CN,zh;q=0.9",
            },
            timeout=timeout,
        )
    except Exception:
        return None
    if resp.status_code != 200:
        return None
    # JSONP 形如：jQuery1234({...}); 或 ({...});
    m = re.search(r"\(({.*})\)\s*;?\s*$", resp.text.strip(), re.DOTALL)
    if not m:
        return None
    try:
        payload = json.loads(m.group(1))
    except Exception:
        return None
    return payload.get("data") if isinstance(payload, dict) else None


def fetch_eastmoney_au9999(timeout=10) -> Optional[GoldPriceData]:
    """
    东方财富 push2 JSONP 实时行情（secid=118.AU9999，上海黄金交易所 Au9999）。
    解析字段含义（参考 push2 文档 + 实际数据反推）：
      f43  = 当前价 × 1000 （元/克，3 位小数）
      f60  = 昨收 × 1000
      f45  = 今开 × 1000
      f44  = 最高 × 1000
      f46  = 最低 × 1000
      f170 = 涨跌额 × 1000
      f169 = 涨跌幅 × 100   （百分比，已含小数位）
      f171 = 振幅 × 100
    """
    fields = "f43,f44,f45,f46,f48,f60,f168,f169,f170,f171,f86,f292"
    for host in _EASTMONEY_HOSTS:
        for ut in _EASTMONEY_UT_CANDIDATES:
            d = _try_eastmoney_once(host, ut, fields, timeout)
            if not d:
                continue
            f43 = d.get("f43")
            if not f43 or f43 <= 0:
                continue
            price = float(f43) / 1000.0
            prev_close = float(d.get("f60", 0) or 0) / 1000.0
            open_price = float(d.get("f45", 0) or 0) / 1000.0
            high = float(d.get("f44", 0) or 0) / 1000.0
            low = float(d.get("f46", 0) or 0) / 1000.0

            # 涨跌额/涨跌幅：优先用 push2 给的，没有就用现价-昨收推算
            change_from_api = float(d.get("f170", 0) or 0) / 1000.0
            pct_from_api = float(d.get("f169", 0) or 0) / 100.0
            if abs(change_from_api) > 0.001:
                change = change_from_api
            elif prev_close > 0:
                change = round(price - prev_close, 3)
            else:
                change = 0.0

            if abs(pct_from_api) > 0.001:
                change_pct = pct_from_api
            elif prev_close > 0:
                change_pct = round(change / prev_close * 100, 3)
            else:
                change_pct = 0.0

            out = GoldPriceData()
            out.currency = "CNY"
            out.unit = "元/克"
            out.price = round(price, 3)
            out.prev_close = round(prev_close, 3)
            out.open_price = round(open_price, 3)
            out.high = round(high, 3)
            out.low = round(low, 3)
            out.change = round(change, 3)
            out.change_pct = round(change_pct, 3)
            out.timestamp = datetime.now()
            out.source = "东方财富(AU9999·SGE)"
            return out
    return None


# ---------------------------------------------------------------------------
# 数据源 3：新浪财经 Au9999（CNY/克）—— 已停推，作为兼容保留
# ---------------------------------------------------------------------------
def fetch_sina_au9999(timeout=10) -> Optional[GoldPriceData]:
    resp = _get(
        "https://hq.sinajs.cn/list=Au9999",
        timeout=timeout,
        extra_headers={"Referer": "https://finance.sina.com.cn"},
        encoding="gbk",
    )
    if not resp:
        return None
    try:
        content = resp.text.split('"')[1]
        parts = content.split(",")
        if len(parts) < 9:
            return None

        d = GoldPriceData()
        d.currency = "CNY"
        d.unit = "元/克"
        d.open_price = float(parts[1])
        d.prev_close = float(parts[2])
        d.price = float(parts[3])
        d.high = float(parts[4])
        d.low = float(parts[5])
        d.change = round(d.price - d.prev_close, 3)
        d.change_pct = round(d.change / d.prev_close * 100, 3) if d.prev_close else 0.0
        d.timestamp = datetime.now()
        d.source = "新浪财经(Au9999)"
        return d
    except Exception:
        return None


# ---------------------------------------------------------------------------
# 数据源 2：GoldPrice.org JSON（支持 CNY / USD）
# ---------------------------------------------------------------------------
def fetch_goldprice_org(currency="CNY", timeout=10) -> Optional[GoldPriceData]:
    cur = currency.upper()
    resp = _get(f"https://data-asg.goldprice.org/dbXRates/{cur}", timeout=timeout)
    if not resp:
        return None
    try:
        data = resp.json()
        item = data["items"][0]
        price_oz = float(item["xauPrice"])
        chg_oz = float(item["chgXau"])
        pct = float(item["pcXau"])

        d = GoldPriceData()
        d.currency = cur
        if cur == "CNY":
            factor = 31.1035
            d.unit = "元/克"
            d.price = round(price_oz / factor, 3)
            d.change = round(chg_oz / factor, 3)
        else:
            d.unit = "$/oz"
            d.price = round(price_oz, 2)
            d.change = round(chg_oz, 2)

        d.change_pct = round(pct, 3)
        d.open_price = round(d.price - d.change, d.currency == "CNY" and 3 or 2)
        d.timestamp = datetime.now()
        d.source = f"GoldPrice.org({cur})"
        return d
    except Exception:
        return None


# ---------------------------------------------------------------------------
# 数据源 3：Yahoo Finance GC=F（USD/oz）+ 可选汇率转换
# ---------------------------------------------------------------------------
def fetch_yahoo_gc(timeout=12) -> Optional[GoldPriceData]:
    """Yahoo Finance 期货 GC=F（COMEX 黄金，美元/盎司）"""
    url = (
        "https://query1.finance.yahoo.com/v8/finance/chart/GC=F"
        "?interval=1d&range=1d&includePrePost=false"
    )
    resp = _get(url, timeout=timeout)
    if not resp:
        # 尝试备用域名
        url2 = (
            "https://query2.finance.yahoo.com/v8/finance/chart/GC=F"
            "?interval=1d&range=1d&includePrePost=false"
        )
        resp = _get(url2, timeout=timeout)
    if not resp:
        return None
    try:
        j = resp.json()
        result = j["chart"]["result"][0]
        meta = result["meta"]

        price = float(meta.get("regularMarketPrice", 0))
        prev_close = float(meta.get("chartPreviousClose", 0) or meta.get("previousClose", 0))
        if not price:
            return None

        change = round(price - prev_close, 2) if prev_close else 0.0
        change_pct = round(change / prev_close * 100, 3) if prev_close else 0.0

        d = GoldPriceData()
        d.currency = "USD"
        d.unit = "$/oz"
        d.price = price
        d.prev_close = prev_close
        d.open_price = float(meta.get("regularMarketOpen", prev_close) or prev_close)
        d.high = float(meta.get("regularMarketDayHigh", 0) or 0)
        d.low = float(meta.get("regularMarketDayLow", 0) or 0)
        d.change = change
        d.change_pct = change_pct
        d.timestamp = datetime.now()
        d.source = "Yahoo Finance(GC=F)"
        return d
    except Exception:
        return None


# ---------------------------------------------------------------------------
# 辅助：获取 USD/CNY 汇率（Yahoo Finance）
# ---------------------------------------------------------------------------
def fetch_usd_cny_rate(timeout=8) -> Optional[float]:
    resp = _get(
        "https://query1.finance.yahoo.com/v8/finance/chart/USDCNY=X"
        "?interval=1d&range=1d",
        timeout=timeout,
    )
    if not resp:
        return None
    try:
        j = resp.json()
        rate = j["chart"]["result"][0]["meta"]["regularMarketPrice"]
        return float(rate)
    except Exception:
        return None


def convert_usd_oz_to_cny_gram(data: GoldPriceData) -> GoldPriceData:
    """将 USD/oz 数据转换为 CNY/克"""
    rate = fetch_usd_cny_rate()
    if not rate:
        rate = 7.25  # 保底汇率

    factor = 31.1035
    new = GoldPriceData()
    new.currency = "CNY"
    new.unit = "元/克"
    new.price = round(data.price * rate / factor, 3)
    new.open_price = round(data.open_price * rate / factor, 3)
    new.high = round(data.high * rate / factor, 3) if data.high else 0.0
    new.low = round(data.low * rate / factor, 3) if data.low else 0.0
    new.change = round(data.change * rate / factor, 3)
    new.change_pct = data.change_pct
    new.prev_close = round(data.prev_close * rate / factor, 3)
    new.timestamp = data.timestamp
    new.source = data.source + f" (汇率≈{rate:.4f})"
    return new


# ---------------------------------------------------------------------------
# 统一对外接口（带故障转移）
# ---------------------------------------------------------------------------
def fetch_gold_price(currency: str = "CNY") -> GoldPriceData:
    """
    获取黄金价格，依次尝试多个数据源
    currency: "CNY" 或 "USD"
    """
    currency = currency.upper()

    if currency == "USD":
        # USD 模式：Yahoo → 新浪 hf_XAU → GoldPrice.org
        for fn in [fetch_yahoo_gc, fetch_sina_hf_xau, lambda: fetch_goldprice_org("USD")]:
            result = fn()
            if result and not result.error:
                return result

    else:  # CNY 模式（以沪金99 / Au9999 实时行情为优先）
        # 1. 新浪财经 gds_AU9999（沪金99，上海黄金交易所 Au99.99 实时）
        result = fetch_sina_gds_au9999()
        if result and not result.error:
            return result

        # 2. 东方财富 push2 JSONP（secid=118.AU9999，SGE Au9999 实时）
        result = fetch_eastmoney_au9999()
        if result and not result.error:
            return result

        # 3. 新浪 Au9999（已停推，保留兼容）
        result = fetch_sina_au9999()
        if result and not result.error:
            return result

        # 4. GoldPrice.org CNY
        result = fetch_goldprice_org("CNY")
        if result and not result.error:
            return result

        # 5. Yahoo USD 转换为 CNY（兜底，会产生一定期货升水与汇率误差）
        result = fetch_yahoo_gc()
        if result and not result.error:
            return convert_usd_oz_to_cny_gram(result)

    # 全部失败
    err = GoldPriceData()
    err.currency = currency
    err.unit = "元/克" if currency == "CNY" else "$/oz"
    err.error = "价格获取失败，请检查网络"
    err.timestamp = datetime.now()
    return err
