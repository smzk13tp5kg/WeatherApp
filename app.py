import streamlit as st
import requests
from datetime import date, timedelta
import re

st.set_page_config(page_title="服装レコメンド", page_icon="🧥", layout="centered")
st.title("🧥 天気×日付×性別で服装レコメンド")
st.caption("Open-Meteo を利用して指定日の天気を取得し、簡易ルールで服装を提案します。APIキー不要。")

# -----------------------------
# APIs
# -----------------------------
GEO_API = "https://geocoding-api.open-meteo.com/v1/search"
WEATHER_API = "https://api.open-meteo.com/v1/forecast"

# -----------------------------
# Helpers
# -----------------------------
def _normalize(s: str) -> str:
    if not s:
        return ""
    s = s.strip()
    # 市/区/町/村/郡/県/府/道 を末尾から除去（マッチしすぎないよう簡易処理）
    s = re.sub(r"(市|区|町|村|郡|県|府|道)$", "", s)
    # 全角半角スペース除去・小文字化
    s = s.replace("　", " ").lower().strip()
    return s

@st.cache_data(show_spinner=False, ttl=24*3600)
def geocode(place: str, country_code: str = "JP"):
    """
    Robust geocoding for Japanese queries. Tries JA then EN, returns best candidate.
    """
    def _query(lang: str):
        params = {"name": place, "count": 10, "language": lang, "format": "json"}
        if country_code:
            params["country_code"] = country_code
        r = requests.get(GEO_API, params=params, timeout=10)
        r.raise_for_status()
        return r.json()

    # Try JA then EN
    data = None
    for lang in ("ja", "en"):
        try:
            data = _query(lang)
            if data.get("results"):
                break
        except Exception:
            continue

    if not data or not data.get("results"):
        return None

    q = _normalize(place)
    # scoring: exact/startswith/contains on name & admin areas
    best = None
    best_score = -1
    for g in data["results"]:
        name = _normalize(g.get("name", ""))
        admin1 = _normalize(g.get("admin1", ""))
        admin2 = _normalize(g.get("admin2", ""))
        score = 0
        if name == q: score += 100
        if name.startswith(q): score += 50
        if q and q in name: score += 30
        if q and (q in admin1 or q in admin2): score += 10
        # Prefer larger population if available
        pop = g.get("population", 0) or 0
        score += min(int(pop // 100000), 20)  # up to +20
        if score > best_score:
            best = g
            best_score = score

    if not best:
        best = data["results"][0]

    return {
        "display": f"{best.get('name')} / {best.get('admin1') or ''} / {best.get('country')}",
        "lat": best["latitude"],
        "lon": best["longitude"],
        "country": best.get("country")
    }

@st.cache_data(show_spinner=False, ttl=60*30)
def get_daily_forecast(lat: float, lon: float, target: date, tz: str = "Asia/Tokyo"):
    start = target.isoformat()
    params = {
        "latitude": lat,
        "longitude": lon,
        "timezone": tz,
        "daily": [
            "temperature_2m_max",
            "temperature_2m_min",
            "precipitation_sum",
            "windspeed_10m_max"
        ],
        "start_date": start,
        "end_date": start,
    }
    r = requests.get(WEATHER_API, params=params, timeout=10)
    r.raise_for_status()
    d = r.json().get("daily", {})
    if not d or not d.get("time"):
        return None
    return {
        "tmax": d["temperature_2m_max"][0],
        "tmin": d["temperature_2m_min"][0],
        "precip": d["precipitation_sum"][0],
        "windmax": d["windspeed_10m_max"][0],  # km/h
    }

def category_by_temp(tmax: float, tmin: float):
    avg = (tmax + tmin) / 2.0
    # 体感目安（℃）
    if avg < 5:
        return "極寒", avg
    if avg < 10:
        return "冬寄り", avg
    if avg < 15:
        return "ひんやり", avg
    if avg < 20:
        return "過ごしやすい", avg
    if avg < 25:
        return "暖かい", avg
    if avg < 30:
        return "暑い", avg
    return "猛暑", avg

def outfit_rules(sex: str, tmax: float, tmin: float, precip: float, windmax: float):
    cat, avg = category_by_temp(tmax, tmin)
    items = []
    notes = []

    # 温度帯ベース
    if cat == "極寒":
        items += ["厚手コート/ダウン", "ニット/フリース", "厚手ボトム", "ヒート系インナー", "マフラー・手袋・ニット帽", "暖かい靴下"]
    elif cat == "冬寄り":
        items += ["ウールコート/中綿ジャケット", "ニット/スウェット", "長袖インナー", "フルレングスボトム"]
    elif cat == "ひんやり":
        items += ["ライトコート/ジャケット", "長袖シャツ or 薄手ニット", "ボトム（フルレングス）"]
    elif cat == "過ごしやすい":
        items += ["長袖シャツ/カーディガン", "薄手ボトム or ミモレ丈スカート", "朝夕に羽織り"]
    elif cat == "暖かい":
        items += ["半袖＋薄手羽織り", "通気性の良いボトム/スカート"]
    elif cat == "暑い":
        items += ["半袖/ノースリーブ", "ショート or 軽量ボトム", "吸湿速乾素材"]
    else:  # 猛暑
        items += ["できるだけ薄手", "ノースリーブ/半袖", "ショート/リネン", "日傘/帽子"]
        notes.append("屋外ではこまめな水分・塩分補給、日陰活用。")

    # 雨・風の補正
    if precip >= 2.0:  # mm/day
        items.append("レインジャケット/撥水アウター")
        items.append("防水シューズ/レインパンプス")
        notes.append("雨量が多い予報。傘＋撥水アウター推奨。")
    elif precip > 0:
        items.append("折りたたみ傘")

    if windmax >= 30:  # km/h 目安: 8m/s相当以上で体感風強め
        notes.append("風が強め。フード付き/風を通しにくい生地が安心。")

    # 性別による提案差分（選好の一例）
    if sex == "女性":
        if cat in ["暖かい", "暑い", "猛暑"]:
            items.append("ワンピース（通気性の良い素材）")
        else:
            items.append("タイツ/ストッキング（必要に応じて）")
    elif sex == "男性":
        if cat in ["ひんやり", "冬寄り", "極寒"]:
            items.append("裏起毛 or フランネルシャツ")
        else:
            items.append("ポロシャツ or バンドカラー長袖")
    else:
        items.append("快適重視のユニセックスアイテム")

    return cat, avg, items, notes

# -----------------------------
# UI: Inputs
# -----------------------------
with st.sidebar:
    st.header("条件を選択")
    place = st.text_input("場所（例：大阪 / 札幌 / 東京駅 など）", value="東京")
    country = st.selectbox("国コード", ["JP", "US", "GB", "FR", "DE", "AU", "CA", "KR", "CN", "TW"], index=0, help="基本はJPでOK。海外都市も検索可能。")
    today = date.today()
    target_date = st.date_input("日付", value=today, min_value=today, max_value=today + timedelta(days=14))
    sex = st.selectbox("性別（提案バリエーション用）", ["女性", "男性", "その他/中性"])
    purpose = st.selectbox("シーン", ["通勤/通学", "オフィスカジュアル", "休日カジュアル", "アウトドア/運動"])

    with st.expander("高度な設定（うまく検索できない時）"):
        manual = st.checkbox("緯度経度を直接入力する")
        lat = lon = None
        if manual:
            lat = st.number_input("緯度 (Latitude)", value=35.0, format="%.6f")
            lon = st.number_input("経度 (Longitude)", value=135.0, format="%.6f")

    submit = st.button("提案を取得")

# -----------------------------
# Main
# -----------------------------
if submit:
    if 'manual' in locals() and manual:
        g = {"display": f"({lat}, {lon})", "lat": lat, "lon": lon, "country": country}
    else:
        g = geocode(place, country_code=country)

    if not g:
        st.error("場所が見つかりませんでした。キーワードを変えるか「高度な設定」で緯度経度を直接入力してください。例：大阪市 / 札幌市 / 東京駅")
        st.stop()

    fc = get_daily_forecast(g["lat"], g["lon"], target_date)
    if not fc:
        st.error("天気情報の取得に失敗しました。時間をおいて再試行してください。")
        st.stop()

    cat, avg, items, notes = outfit_rules(sex, fc["tmax"], fc["tmin"], fc["precip"], fc["windmax"])

    st.subheader("📍 対象")
    st.write(f"{g['display']} / {target_date.isoformat()} / シーン: {purpose}")

    col1, col2, col3, col4 = st.columns(4)
    with col1:
        st.metric("最高気温", f"{fc['tmax']:.1f} ℃")
    with col2:
        st.metric("最低気温", f"{fc['tmin']:.1f} ℃")
    with col3:
        st.metric("降水量(合計)", f"{fc['precip']:.1f} mm")
    with col4:
        st.metric("最大風速", f"{fc['windmax']:.0f} km/h")

    st.markdown("---")
    st.subheader(f"🧭 体感カテゴリ: **{cat}**（平均 {avg:.1f} ℃）")

    # シーン補正
    scene_extra = []
    if purpose == "通勤/通学":
        scene_extra = ["歩きやすい靴", "防シワ素材"]
    elif purpose == "オフィスカジュアル":
        scene_extra = ["ジャケット/きれいめ羽織り", "落ち着いた色味"]
    elif purpose == "休日カジュアル":
        scene_extra = ["楽なボトム", "リラックス素材"]
    else:
        scene_extra = ["吸汗速乾トップス", "キャップ/サングラス"]

    final_list = list(dict.fromkeys(items + scene_extra))

    st.subheader("👗 提案アイテム")
    st.write("\n".join([f"- {it}" for it in final_list]))

    if notes:
        st.info("\n".join([f"• {n}" for n in notes]))

    st.caption("※ 本アプリの提案は一般的な目安です。体質や屋内外の滞在時間に応じて調整してください。")
else:
    st.info("左のサイドバーで条件を選び、「提案を取得」を押してください。大阪/札幌/東京駅 なども検索できます。")
